# Project status: insurance-analytics-project

Last checked: 7 Dec 2026, by reading the code on `main`. This is practice work built during my career
break. It copies the *shape* of a benefits data job; it is not an employer system.

## Purpose

Each client sends claims in its own file layout. The pipeline maps them to one standard layout, loads
them, checks them, and publishes reports. It is my main hands-on repo for Data Platform Engineer
interviews.

## How data moves through it

1. **Read the client file** (`src/client_ingest.py`). A YAML file per client (`config/clients/client_a.yaml`)
   renames the client's columns to the standard names. Missing columns get default values.
2. **Load Postgres** (`src/load.py`). Drops the whole `insurance` schema, recreates member, provider and
   claim, then inserts the three tables.
3. **Summarise** (`src/transform.py`). Joins the three tables and writes 5 CSVs: KPIs by age band, monthly
   totals, loss ratio, network use, diagnosis totals.
4. **Predict high-cost members** (`src/model.py`). Logistic regression on age, region and network. Writes
   one accuracy number.
5. **Build the warehouse** (`src/dw_load.py`). Rebuilds a DuckDB star schema (dim_member, dim_provider,
   dim_date, fact_claims, summary tables), then runs `run_quality_checks`.
6. **Publish** (`src/report.py`, `src/generate_html_report.py`). Excel workbook and Plotly HTML dashboard.

## Current state

| Area | What is there | What is missing or weak |
| --- | --- | --- |
| Client mapping | Per-client YAML; checks that member and provider IDs on claims exist | Missing columns are filled with made-up defaults instead of failing (`_SCHEMA_DEFAULTS` in `src/kaggle_ingest.py`: service date 2023-01-01, diagnosis Z00, procedure 99213) |
| Postgres load | Rejects codes longer than 8 characters; trims long text fields | Full drop and reload every run. The client's claim number is dropped and Postgres makes a new one. Member and provider numbers are re-made each run in file order. The drop and the 3 inserts are separate steps, so a failure halfway leaves empty or partial tables |
| Summaries | 5 summary CSVs | Age comes from today's date, so reruns on different days can give different age bands (`transform.py`, `dw_load.py`, `model.py`, `kaggle_ingest.py`; `dim_date` end date too) |
| Warehouse | Star schema; checks for empty tables, duplicate claims, broken links, empty keys | Tables are emptied then refilled with no transaction. No count or total check against Postgres or the source file. `dim_member` keeps no history. `diagnosis_summary.csv` is never loaded (4 of 5 CSVs are) |
| Model | Runs; handles tiny CI data | Accuracy only, which looks good on a 10% target even when the model is weak. A member seen in and out of network becomes 2 rows. No tests |
| Tests | About 105: client ingest 12, Kaggle ingest 41, transform 14, Excel 19, HTML 15, warehouse 3, database 1 | Nothing for `src/load.py` or `src/model.py` |
| CI | ruff, mypy, bandit, pytest against Postgres, SonarCloud, per-client matrix, daily run 18:30 UTC | pylint and the Sonar inputs end in `\|\| true`; every step in `scripts/check_quality.sh` ends in `\|\| true`; 4 client-analytics steps have `continue-on-error`; no coverage floor. The client matrix runs on Kaggle data, not client-layout files |
| Airflow | DAG with retries and a 06:00 schedule | Never run. Only the Kaggle path, not client files. Its docstring says the load "truncates", but it drops the schema |
| Client A mapping | Maps `charge_amt` to `paid_amount`, billed set to 0 | With billed at 0, the loss ratio for client files is always blank |

## Open tasks

Numbers match the backlog in
[about-me/interview-prep/prompts/data-platform-engineer.md](https://github.com/sahithisarvepalli/about-me/blob/main/interview-prep/prompts/data-platform-engineer.md).
Dates come from the
[study plan](https://github.com/sahithisarvepalli/about-me/blob/main/interview-prep/data-platform-plan/study-plan.md).
When a task is pushed and its test passes, strike it through here and in the backlog.

| # | Task | Done when | When |
| --- | --- | --- | --- |
| 2 | Pass in a run date instead of today's date (include `dim_date`'s end date) | Two runs with the same date give identical files | Tue 08-Dec |
| 1 | Make the DuckDB reload all-or-nothing | A load that fails after dim_member leaves the old data in place | Wed 09 – Thu 10-Dec |
| 14, 13 | Load `diagnosis_summary.csv` into DuckDB; fix client A's `charge_amt` mapping | Table exists and is checked; loss ratio shows a number | Sat 12 / Sun 13-Dec (optional) |
| 3 | Fail loudly on a bad client file: missing column, extra column, wrong type. No more made-up dates or codes | 3 tests pass; the error names client, file and column | Tue 15 – Thu 17-Dec |
| 12 | Add a made-up file in client A's layout and run it in the client matrix | CI tests the client mapping end to end | Sat 19 / Sun 20-Dec (optional) |
| 11 | Keep client + source claim number (unique pair); keep member and provider numbers stable | Loading the same file twice gives the same keys | Sat 02 / Sun 03-Jan, before Tue 05-Jan |
| 4 | Replace the full reload with an upsert + `load_audit` table, in one transaction | Rerunning the same file changes nothing and logs one audit row | Wed 23-Dec, Mon 04 – Tue 05-Jan |
| 9 | Tests for `src/load.py`, then `src/model.py` | Bad row rejected and counted; failed load logged as failed; model writes its metrics on a fixed dataset | Wed 06-Jan; Sat 09 / Sun 10-Jan (optional) |
| 6 | Keep member history in `dim_member` (type 2) | A member who moves region has 2 rows with the right dates; claims link to the right one | Tue 12 – Wed 13-Jan |
| 5 | Late-arriving claims update only their own month, with a change log | A March claim arriving in May changes only March | Thu 14, Mon 18-Jan |
| 7 | Count and total check: source file → Postgres → DuckDB; block the report if it fails | One dropped row stops publishing | Tue 19 – Wed 20-Jan |
| 8 | Real CI gates: remove `\|\| true` and `continue-on-error`, add a coverage floor (also `scripts/check_quality.sh`, `client-analytics.yml`) | A lint or coverage drop fails the build | Thu 21-Jan |
| 10 | Run the Airflow DAG: timeouts, no retry on bad files, failure callback; fix the "truncates" docstring | A bad file stops the DAG once and logs task, run and error | Thu 28-Jan, Mon 01-Feb |
| 15 | Model clean-up: one row per member; report precision and recall | Metrics file shows more than accuracy | After Fri 05-Feb |

## What I can say in interviews

- Built today: the pipeline above, its tests, CI, and the warehouse quality checks.
- Not built until pushed with a passing test: everything in the open tasks table. Describe those as
  "planned" or "in progress", never as done.
