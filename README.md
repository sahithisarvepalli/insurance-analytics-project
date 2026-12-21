# Insurance Analytics

[![CI](https://github.com/sahithisarvepalli/insurance-analytics-project/actions/workflows/ci-postgres.yml/badge.svg)](https://github.com/sahithisarvepalli/insurance-analytics-project/actions/workflows/ci-postgres.yml)
[![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=coverage)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Reliability Rating](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=reliability_rating)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=sahithisarvepalli_insurance-analytics-project&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=sahithisarvepalli_insurance-analytics-project)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A claims data pipeline in Python and PostgreSQL. It maps each client's file layout to one schema, loads
it, computes KPIs, scores high-cost members, builds a DuckDB star schema with data checks, and
publishes Excel and HTML reports.

**Live reports:** [sahithisarvepalli.github.io/insurance-analytics-project](https://sahithisarvepalli.github.io/insurance-analytics-project/)

Why it exists, what is built, and the roadmap: [docs/vision.md](docs/vision.md).

## Pipeline

```
ingest (per-client YAML mapping) → load (PostgreSQL) → [transform, model] → DuckDB star schema → reports
```

| Stage     | Module                                   | SAS equivalent           |
| --------- | ---------------------------------------- | ------------------------ |
| Ingest    | `kaggle_ingest.py`, `client_ingest.py`   | `PROC IMPORT`            |
| Load      | `load.py`                                | `LIBNAME` + `PROC SQL`   |
| Transform | `transform.py`                           | `PROC MEANS` / `PROC SQL`|
| Model     | `model.py`                               | `PROC LOGISTIC`          |
| Warehouse | `dw_load.py`                             | `PROC DATASETS`          |
| Reports   | `report.py`, `generate_html_report.py`   | `ODS Excel` / `ODS HTML` |

It runs daily on GitHub Actions, once per client, and also as an Airflow DAG.

## Quick start

Open the repo in VS Code and choose **Reopen in Container**. PostgreSQL and all dependencies are set
up for you. Then:

```bash
make kaggle-load     # needs KAGGLE_USERNAME and KAGGLE_KEY
make pipeline-local  # transform → model → warehouse → dashboard
make test
```

To rebuild the files for a past day, give the run date. Ages, age bands and the date dimension are
worked out on that date, not on today's, so the rerun matches the original:

```bash
RUN_DATE=2026-12-08 make pipeline-local   # or --run-date 2026-12-08 on any step
```

Airflow sets `RUN_DATE` to each run's logical date. Without it, the run date is today.

Running without the dev container, on WSL, or with Airflow: see [docs/setup.md](docs/setup.md).

## Documentation

Developer docs live in [docs/](docs/README.md): architecture and design decisions, setup and
gotchas, orchestration and the Airflow smoke test, CI quality gates, and the reports site.

## License

MIT, see [LICENSE](LICENSE).
