# Why this exists and where it is going

## 1. Motivation

Benefits and insurance clients each send data in their own layout. For years that work has run as
mainframe batch: SAS, SQL and JCL jobs that map each client's file to a standard model, load DB2,
reconcile counts and produce reports on a Control-M schedule. The pattern is sound. What is hard is
everything around it: changing a mapping safely, testing a job before it runs at 2 a.m., and seeing
what a run did without reading logs.

This repo rebuilds that same pattern in Python and SQL, with the parts batch jobs usually lack:
mappings as config, tests that run against a real database on every change, data checks that stop
a bad run, and a page that shows what each run did.

## 2. What is built today

| Area | Built and working |
| ---- | ----------------- |
| Ingest | One YAML file per client maps its column names to the pipeline schema and fills defaults for missing fields. Sources are client CSVs or public Kaggle datasets. Member and provider tables are derived from the claims file when a client does not send them. |
| Load | PostgreSQL with surrogate keys. Code columns that are too wide for the schema stop the load instead of being cut. Each run is a full refresh. |
| Transform and model | Five KPI outputs (KPIs, monthly trend, loss ratio, network use, diagnosis cost) and a logistic regression that flags the top 10% of members by paid amount. |
| Warehouse | DuckDB star schema (`fact_claims` plus member, provider and date dimensions). `run_quality_checks` fails the run on empty dimensions, duplicate claim IDs, orphan keys or NULL keys. |
| Reports | Excel workbook and an HTML dashboard per client, published to GitHub Pages. Row counts per stage and check results sit behind an encrypted service login. |
| Orchestration | A daily GitHub Actions run, once per client in parallel. An Airflow DAG with retries, checked in CI by a smoke test. |
| Quality | ruff, mypy, bandit and radon on every PR; pytest against PostgreSQL; SonarCloud analysis. |

Honest limits are listed in [architecture.md](architecture.md#known-limits).

## 3. Client data scope

| Data | Today | Planned |
| ---- | ----- | ------- |
| Claims feeds | Yes: CSV, any column names via the client YAML | Fixed-width files |
| Member records | Yes, from a members file or derived from claims | Enrollment history (SCD type 2) |
| Provider records | Yes, from a providers file or derived from claims | |
| Policy administration | No | Candidate for a later phase |
| Billing and premium extracts | No | Candidate for a later phase |
| Late-arriving claims | No; picked up only by the next full refresh | Recompute only the affected months |
| Schema drift | No; unmapped columns are dropped silently | A per-client data contract that fails loudly |

## 4. Target state (not built yet)

Everything in this section is the direction of travel, not current capability.

- **Layered storage.** Raw files land unchanged (bronze), are conformed to the standard model
  (silver), and are aggregated for reporting (gold), so any number can be traced back to its file.
- **Incremental loads.** Upserts instead of full refresh, with a `load_audit` table recording what
  each run added or changed. Rerunning the same file changes nothing.
- **Data contracts.** Each client's expected columns, types and keys are declared and checked on
  arrival, before anything loads.
- **Reconciliation as a gate.** Counts and totals must match from source to PostgreSQL to DuckDB
  before reports publish.
- **Scale-ready.** The same stages runnable on PySpark when volumes need it.
- **Strict CI gates.** Minimum coverage and lint gates that block, not warn.

## 5. Roadmap

| Step | Now | Next | Target |
| ---- | --- | ---- | ------ |
| Warehouse reload | `DELETE` + `INSERT` per table | One transaction, tested with a mid-run failure | Staging tables swapped in atomically |
| Repeatable output | `age_band` uses today's date | Pass `as_of_date` so two runs match | Every derived field driven by run date |
| Schema drift | Absorbed silently | Per-client contract that fails loudly | Contracts checked before bronze → silver |
| Load strategy | Full refresh | Incremental upsert plus `load_audit` | CDC-style loads, late claims by month |
| Member history | Overwritten | SCD type 2 `dim_member` | Full history across dimensions |
| Reconciliation | Shown on diagnostics page | Gates CI and publishing | Gates every layer |
| CI gates | Some steps non-blocking | Coverage minimum, blocking lint | Same gates reused across repos |
| Orchestration | Airflow smoke-tested | Full DAG run with timeouts and failure alerts | Same DAG on managed Airflow |
| Scale | pandas and DuckDB | | PySpark and Delta for large clients |
