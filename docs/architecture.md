# Architecture

## Data flow

```mermaid
flowchart LR
    S["Source files<br/>Kaggle or client CSV"] -->|"YAML column map"| I["ingest"]
    I --> L["load.py<br/>PostgreSQL insurance schema"]
    L --> T["transform.py<br/>5 KPI CSVs"]
    L --> M["model.py<br/>model_metrics.txt"]
    L --> W["dw_load.py<br/>DuckDB star schema + checks"]
    T --> W
    T --> R["report.py (Excel)<br/>generate_html_report.py (HTML)"]
    M --> R
    R --> P["build_pages.py<br/>GitHub Pages site"]
```

Transform and model both read PostgreSQL and can run in parallel. The warehouse load needs the
transform CSVs for its summary tables.

## Stages

| Stage     | Code                                     | Output                                                       |
| --------- | ---------------------------------------- | ------------------------------------------------------------ |
| Ingest    | `kaggle_ingest.py`, `client_ingest.py`   | DataFrames in the pipeline schema                            |
| Load      | `load.py`                                | `insurance.member`, `insurance.provider`, `insurance.claim`  |
| Transform | `transform.py`                           | `kpis`, `monthly`, `loss_ratio`, `network_summary`, `diagnosis_summary` CSVs |
| Model     | `model.py`                               | Logistic regression; high cost = top 10% of paid total       |
| Warehouse | `dw_load.py`                             | `insurance_dw.duckdb`, `build/reports/dw_quality.json`       |
| Reports   | `report.py`, `generate_html_report.py`   | `insurance_summary.xlsx`, `dashboard.html`                   |
| Site      | `build_pages.py`                         | Pages hub, see [reports.md](reports.md)                      |

Shared helpers (DB engine, config loading) are in `utils.py`; output paths are in `paths.py`.

## Tables

**PostgreSQL (`insurance` schema)**, DDL in [`src/sql/ddl_create_tables.sql`](../src/sql/ddl_create_tables.sql):
`member`, `provider`, `claim`. Claims reference members and providers through surrogate keys that
`load.py` assigns.

**DuckDB warehouse**, DDL in [`src/sql/ddl_dw.sql`](../src/sql/ddl_dw.sql):

| Table                | Type      | Source                                         |
| -------------------- | --------- | ---------------------------------------------- |
| `dim_member`         | Dimension | `insurance.member` plus derived `age_band`     |
| `dim_provider`       | Dimension | `insurance.provider`                           |
| `dim_date`           | Dimension | Generated calendar                             |
| `fact_claims`        | Fact      | `insurance.claim`                              |
| `summary_*`          | Summary   | The transform CSVs                             |

`run_quality_checks` then fails the load if a dimension is empty, a `claim_id` repeats, a fact row
has no matching member, provider or date, or a key is NULL.

## Design decisions

| Decision | Why |
| -------- | --- |
| Per-client YAML column maps (`config/clients/`, `config/kaggle.yaml`) | A new client layout is a config change, not a code change |
| Light transform before load, the rest after (EtLT) | Only rows that fit the schema reach PostgreSQL; aggregation runs on loaded data |
| PostgreSQL for the operational store, DuckDB for analytics | Relational integrity on load; fast columnar queries for reporting |
| One job per stage, each a `python -m src.<stage>` CLI | Each stage can be rerun, tested and scheduled on its own |
| Warehouse reload is one transaction; checks run before commit | A failed load or failed check rolls back, so reports keep reading the last good load |
| Static Pages site, diagnostics encrypted in the page | Free hosting with no server; see [reports.md](reports.md) |
| Airflow tasks run in a separate Python venv | Airflow 2.10 needs SQLAlchemy 1.4; the pipeline needs 2.x |

## Known limits

These are open on purpose and tracked as future work:

- **Full refresh.** `load.py` drops and recreates the `insurance` schema on every run, then inserts.
  The drop and the inserts are separate transactions, so a failed insert leaves the tables empty.
- **Age is whole days // 365**, which ignores leap days, so a member counts a year older a few days
  before their birthday. Ages are worked out on the run date (`--run-date` or `RUN_DATE`), so reruns match.
- **No schema-drift check on Kaggle data.** Client files are checked against a contract in
  `client_ingest.py` and fail on a missing, extra or wrongly typed column. The Kaggle path still fills
  missing columns from `_SCHEMA_DEFAULTS` (service date 2023-01-01, diagnosis Z00, procedure 99213).
- **No end-to-end reconciliation gate.** Row counts per stage are shown on the diagnostics page but
  do not stop the pipeline.
- **No history.** `dim_member` is overwritten (no SCD type 2) and late-arriving claims are only
  picked up by the next full refresh.
