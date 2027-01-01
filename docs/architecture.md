# Architecture

## Data flow

```mermaid
flowchart LR
    S["Source files<br/>Kaggle or client CSV"] -->|"YAML column map"| I["ingest"]
    I --> L["load.py<br/>PostgreSQL insurance schema"]
    L --> T["transform.py<br/>7 summary CSVs"]
    L --> M["model.py<br/>model_metrics.csv"]
    L --> W["dw_load.py<br/>DuckDB star schema + checks"]
    T --> W
    T --> R["report.py (Excel)<br/>generate_html_report.py (HTML)"]
    M --> R
    R --> P["build_pages.py<br/>GitHub Pages site"]
```

Transform and model both read PostgreSQL and can run in parallel. The warehouse load also needs the
transform CSVs, for its summary tables.

## Stages

| Stage | Code in `src/` | Output | SAS equivalent |
| ----- | -------------- | ------ | -------------- |
| Ingest | `kaggle_ingest.py`, `client_ingest.py` | DataFrames in the pipeline schema | `PROC IMPORT` |
| Load | `load.py` | `insurance.member`, `insurance.provider`, `insurance.claim` | `LIBNAME` + `PROC SQL` |
| Transform | `transform.py` | `kpis`, `monthly`, `paid_to_billed`, `network_summary`, `diagnosis_summary`, `provider_summary` and `condition_summary` CSVs | `PROC MEANS` / `PROC SQL` |
| Model | `model.py` | `model_metrics.csv`: how well a logistic regression finds the top 10% of members by paid amount ([details](#the-high-cost-model)) | `PROC LOGISTIC` |
| Warehouse | `dw_load.py` | `insurance_dw.duckdb`, `dw_quality.json` | `PROC DATASETS` |
| Reports | `report.py`, `generate_html_report.py` | `insurance_summary.xlsx`, `dashboard.html` | `ODS EXCEL` / `ODS HTML` |
| Site | `build_pages.py` | GitHub Pages site, see [reports.md](reports.md) | |

Shared code: `utils.py` (database connection), `run_date.py` (the run date), `paths.py` (keeps
command-line paths inside the repo), `privacy.py` ([small cell suppression](small-cell-suppression.md)),
`source_data.py` ([missing columns and amount names](reports.md#missing-columns)), `file_contract.py`
(the [file checks](#client-file-rules) for client and Kaggle files).

## Tables

**PostgreSQL**, schema `insurance` ([DDL](../src/sql/ddl_create_tables.sql)): `member`, `member_condition`,
`provider` and `claim`. A claim must have a member, a provider and a paid amount, and a member's
coverage cannot end before it starts, so a load that skips a check still cannot store them. Text
member and provider IDs are replaced with integer keys on load; `person_id`, `provider.source_id`
and `claim.source_claim_id` keep the source's IDs, so a figure can be traced to its file line. `member_condition` has one row per member
and chronic condition, and is filled only by a Kaggle dataset with `conditions` in its config.

**DuckDB** ([DDL](../src/sql/ddl_dw.sql)):

| Table | Source |
| ----- | ------ |
| `dim_member` | `insurance.member` with `person_id`, plus `age_band` |
| `dim_provider` | `insurance.provider` |
| `dim_date` | Generated: 1990-01-01 to one year after the run date |
| `fact_claims` | `insurance.claim` with `source_claim_id`; amounts are `DECIMAL(12,2)` |
| `summary_kpis`, `summary_monthly`, `summary_paid_to_billed`, `summary_network`, `summary_provider`, `summary_condition` | The matching transform CSVs |

`run_quality_checks` in `dw_load.py` fails the load if:

- `dim_member`, `dim_date` or `fact_claims` is empty
- a `claim_id` repeats
- a claim has no matching member or provider
- a claim has no matching date, unless the source has no dates at all
- a dimension key is NULL

It also fails if the claim count or paid total in `fact_claims` or any transform CSV differs from
PostgreSQL (`unmatched_totals`). `condition_summary.csv` is not compared, because a member with two
conditions counts in both.

## The high-cost model

`model.py` predicts which members are in the top 10% by paid total, from age, region, network
status, smoking and chronic conditions. A feature the source lacks is not used.

- 20% of members are held back, with a fixed seed, and every score comes from them.
- The top-10% cut-off is worked out on training members only, so test members do not set their own labels.
- Only 10% of members are high-cost, so both classes weigh the same in training.
- A region with fewer than 100 training members joins the other small ones.
- Each chronic condition is its own yes/no feature. A member with none listed counts as not having it.
- With fewer than 55 high-cost members, no model is trained: under 11 would be left to test on.

Accuracy is not reported, because calling nobody high-cost is already 90% accurate. The report shows:

| Measure | Meaning | Guessing gives |
| ------- | ------- | -------------- |
| AUC | How well the model ranks high-cost members above others | 0.5 |
| High-cost members found | Share of high-cost members the model flags | The share of members flagged |
| Correct flags | Share of flagged members who are high-cost | 10% |

With an AUC under 0.6, `model_metrics.csv` adds a "Close to guessing" verdict, which the dashboard,
workbook and job summary all show, so the scores are not read as a model to act on.

The features and the costs come from the same file and period, so the scores show how well the model
explains that period's costs. They do not show how well it would forecast the next year's.

## Client file rules

`client_ingest.py` checks each client CSV after renaming its columns. A file that breaks a rule stops
the load with an error naming the client, the file and each column.

| Rule | Detail |
| ---- | ------ |
| Required claim columns | `member_id`, `provider_id`, `service_date`, `diagnosis_code`, `procedure_code`, `paid_amount`. No blanks, and the YAML cannot set defaults |
| Optional columns | Any other schema column. If the client does not send it, it stays empty |
| No unknown columns | Map each extra column, or list it under `ignore_columns` |
| Types | Numbers and dates must parse. Dates are ISO (`2023-01-31`) unless `date_format` is set |
| Date range | `service_date` must fall between 1990-01-01 and one year after the run date |
| No repeated claims | If the file has a `claim_id`, no two rows may share one |
| Coverage dates | A member's `termination_date` cannot be before their `effective_date` |
| Text width | A value longer than its column, such as a code over 8 characters or a region over 50, is refused, not cut |

Members and providers are derived from the claims file when a client sends no separate files.

Kaggle files go through the same checks in `kaggle_ingest.py`, with a smaller required set, because
a Kaggle file has fewer columns. A file stops the load when a column named in its column map is gone,
a mapped value has the wrong type, `paid_amount` is missing or blank, a member, provider or service
date is blank, or a claim is dated outside the warehouse's range. Unmapped Kaggle columns are dropped.

These load without an error:

- **Negative amounts** count as reversals and reduce the totals. The load logs how many there are.
- **Members with no age** have no age band, and the model leaves them out. If no member has an age, the
  model uses the other features. With no features at all, it is not trained.

## Design decisions

| Decision | Why |
| -------- | --- |
| Missing source columns stay empty | A default would be published as if it were a finding |
| Column maps in YAML | A new client layout is a config change, not a code change |
| Light mapping before load, aggregation after (EtLT) | Only rows that fit the schema reach PostgreSQL |
| PostgreSQL for loading, DuckDB for analytics | Foreign keys on load, fast columnar queries for reporting |
| One command per stage | Each stage can be rerun, tested and scheduled alone |
| Each load is one transaction; the warehouse is checked before its commit | A failed load rolls back, and reports keep reading the last good one |
| One run date for every stage | Rerunning a past day gives the same ages and age bands |

## Known limits

- **Acme and MedTrust have made-up IDs.** Their Kaggle files have no member or provider IDs, so each claim
  is its own member and all claims share provider 1. The provider report is left out for them.
- **Only Kaggle files are pinned.** Each Kaggle file must match its row count and SHA-256. A client CSV
  is checked against its column contract, but its totals are not compared with the file.
- **Repeated claims are caught only by `claim_id`.** A client file without that column, or the
  insurance charges and healthcare admissions Kaggle files, which have none, can still hold the same
  claim twice.
- **No history.** Each run is a full refresh, so `dim_member` holds only the latest values.

Planned fixes: [vision.md](vision.md#roadmap).
