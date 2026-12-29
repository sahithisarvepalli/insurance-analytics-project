# Insurance Analytics

[![CI](https://github.com/sahithisarvepalli/insurance-analytics-project/actions/workflows/ci-postgres.yml/badge.svg)](https://github.com/sahithisarvepalli/insurance-analytics-project/actions/workflows/ci-postgres.yml)

A claims data pipeline in Python and PostgreSQL. It maps each client's file layout to one schema, loads
it, computes KPIs, tests a model that predicts high-cost members, builds a checked DuckDB star schema, and publishes Excel
and HTML reports.

**Live reports:** [sahithisarvepalli.github.io/insurance-analytics-project](https://sahithisarvepalli.github.io/insurance-analytics-project/),
built from public Kaggle data, not real client data.

**Pipeline details:** [row counts, data checks and star schema](https://sahithisarvepalli.github.io/insurance-analytics-project/pipeline-details.html)
of the run behind the live reports.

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

The sample is small, so the dashboard hides some groups to protect privacy. For the full 1,338-row
Kaggle dataset (one row per person), set `KAGGLE_USERNAME` and `KAGGLE_KEY`, then run `make kaggle-load` and
`make pipeline-local` again.

`make help` lists every command. To run without the dev container, see [docs/setup.md](docs/setup.md).

## Documentation

| Doc | Covers |
| --- | ------ |
| [beginner-guide.md](docs/beginner-guide.md) | New here? The whole project from the basics, following one claim through every step |
| [setup.md](docs/setup.md) | Local install, your own CSV, reruns for a past date, tests, troubleshooting |
| [architecture.md](docs/architecture.md) | Stages, tables, client file rules, design decisions, known limits |
| [orchestration.md](docs/orchestration.md) | The nightly GitHub Actions run and the Airflow DAG |
| [reports.md](docs/reports.md) | Report outputs, missing columns, the Pages site |
| [data-sources.md](docs/data-sources.md) | Where each dataset comes from, its licence, and what is left out |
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
scripts/        local dashboard server
notebooks/      sample SQL for the warehouse
```

`data/` and `outputs/` are created at run time and never committed.

## License

[MIT](LICENSE)
