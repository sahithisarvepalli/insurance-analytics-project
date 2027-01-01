# Vision and roadmap

## Why this exists

Insurance and benefits clients each send data in their own layout. That work often runs as mainframe
batch: SAS, SQL and JCL jobs map each file to a standard model, load DB2, reconcile counts and produce
reports on a Control-M schedule. The pattern is sound. The hard parts are changing a mapping safely,
testing a job before it runs at 2 a.m., and seeing what a run did without reading logs.

This repo rebuilds the pattern in Python and SQL with those parts included: mappings as config, tests
against a real database, checks that stop a bad run, and a page that shows what each run did.

What is built is in [architecture.md](architecture.md), including its
[known limits](architecture.md#known-limits).

## Data scope

| Data | Today | Planned |
| ---- | ----- | ------- |
| Claims | CSV, any column names | Fixed-width files |
| Members | From a members file, or derived from claims | Enrollment history |
| Providers | From a providers file, or derived from claims | |
| Late-arriving claims | Picked up by the next full refresh | Recompute only the affected months |
| Policy, billing and premium | Not covered | Possible later phase |

The Medicare client uses one year of the CMS synthetic claims, copied to Kaggle ([data-sources.md](data-sources.md)).
All three years, with doctor visits and prescriptions, are in the
[CMS synthetic Medicare claims](https://www.cms.gov/Research-Statistics-Data-and-Systems/Downloadable-Public-Use-Files/SynPUFs):
public, no real patients, and real claims layouts.

## Roadmap

Only the **Today** column is built.

| Area | Today | Next | Target |
| ---- | ----- | ---- | ------ |
| Layout changes | Client and Kaggle files checked before load | A check report per load | Contracts in the [Open Data Contract Standard](https://bitol-io.github.io/open-data-contract-standard/latest/home) format |
| Load | Full refresh in one transaction | Upsert plus a `load_audit` table | Only new or changed rows |
| Reconciliation | Counts and paid totals must match from PostgreSQL onwards | Compare with the source file too | A gate at every stage |
| Member history | Overwritten | [Type 2](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/type-2/) `dim_member` | History in every dimension |
| Storage | PostgreSQL, then DuckDB | Keep each source file unchanged | [Bronze, silver and gold layers](https://docs.databricks.com/aws/en/lakehouse/medallion) |
| Client mapping | YAML column map | A check report per client after each load | A reviewed [source-to-target spec](https://ohdsi.github.io/TheBookOfOhdsi/ExtractTransformLoad.html) per client, as in OMOP |
| CI | `lint`, `coverage` and `airflow-smoke` must pass before a merge | Require the `client-analytics` runs too | |
| Airflow | Smoke test in CI | Full DAG run with timeouts and alerts | Managed Airflow |
| Scale | pandas and DuckDB | | PySpark and Delta, only for a client that needs it |
