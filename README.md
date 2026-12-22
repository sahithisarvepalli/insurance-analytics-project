# Insurance Analytics

[![CI](https://github.com/sahithisarvepalli/insurance-analytics-project/actions/workflows/ci-postgres.yml/badge.svg)](https://github.com/sahithisarvepalli/insurance-analytics-project/actions/workflows/ci-postgres.yml)
[![Quality gate](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=coverage)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Security rating](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Reliability rating](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Maintainability rating](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)

A claims data pipeline in Python and PostgreSQL. It maps each client's file layout to one schema, loads
it, computes KPIs, scores high-cost members, builds a checked DuckDB star schema, and publishes Excel
and HTML reports.

**Live reports:** [sahithisarvepalli.github.io/insurance-analytics-project](https://sahithisarvepalli.github.io/insurance-analytics-project/),
built from public Kaggle data, not real client data.

## How it works

```
source CSV → PostgreSQL → KPIs + model → DuckDB star schema → Excel, HTML dashboard, Pages site
```

- Each stage is a separate command, `python -m src.<stage>`.
- A new client layout is a YAML column map in `config/clients/`, not new code.
- GitHub Actions runs the pipeline every night, once per client. An Airflow DAG runs it locally.

Stages, tables and design decisions: [docs/architecture.md](docs/architecture.md).

## Quick start

You need Docker and VS Code with the Dev Containers extension.

1. Clone the repo, open it in VS Code and choose **Reopen in Container**. This starts PostgreSQL,
   installs the dependencies and loads 20 sample claims.
2. In the container terminal:

   ```bash
   make pipeline-local    # KPIs → model → warehouse → outputs/dashboard.html
   make serve-dashboard   # http://localhost:8000
   ```

The sample is small, so the dashboard hides some groups to protect privacy. For the full 1,338-claim
Kaggle dataset, set `KAGGLE_USERNAME` and `KAGGLE_KEY`, then run `make kaggle-load` and
`make pipeline-local` again.

`make help` lists every command. To run without the dev container, see [docs/setup.md](docs/setup.md).

## Documentation

| Doc | Covers |
| --- | ------ |
| [setup.md](docs/setup.md) | Local install, your own CSV, reruns for a past date, tests, troubleshooting |
| [architecture.md](docs/architecture.md) | Stages, tables, client file rules, design decisions, known limits |
| [orchestration.md](docs/orchestration.md) | The nightly GitHub Actions run and the Airflow DAG |
| [reports.md](docs/reports.md) | Report outputs, the Pages site and its service login |
| [small-cell-suppression.md](docs/small-cell-suppression.md) | Why small groups are hidden in published reports |
| [ci.md](docs/ci.md) | CI jobs, what blocks a build, releases |
| [vision.md](docs/vision.md) | Why the project exists and what comes next |

## Repository layout

```
src/            pipeline stages; sql/ holds the PostgreSQL and DuckDB tables
config/         database and Kaggle config; clients/ holds the client column maps
tests/          pytest; integration/ tests the warehouse load
airflow/        DAG and Docker setup for local Airflow
.github/        workflows, composite actions, helper scripts
.devcontainer/  dev container: Python 3.11 and PostgreSQL 15
scripts/        sample data generator, local dashboard server
notebooks/      SQL and pandas exploration
examples/       standalone Python scripts and SAS ↔ pandas comparisons
```

`data/` and `outputs/` are created at run time and never committed.

## License

[MIT](LICENSE)
