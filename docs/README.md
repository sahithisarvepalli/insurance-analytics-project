# Developer docs

| Doc                                    | Read it when you want to                                             |
| -------------------------------------- | -------------------------------------------------------------------- |
| [vision.md](vision.md)                 | See why it exists, what is built, data scope and the roadmap          |
| [architecture.md](architecture.md)     | Understand the stages, tables, design decisions and known limits     |
| [setup.md](setup.md)                   | Run it locally: dev container, WSL, env vars, troubleshooting        |
| [orchestration.md](orchestration.md)   | Run it on a schedule: GitHub Actions and Airflow, plus the smoke test |
| [ci.md](ci.md)                         | Know what CI checks, what blocks a merge and what does not yet       |
| [reports.md](reports.md)               | Work on the Pages site, the service login or the local dashboard     |
| [small-cell-suppression.md](small-cell-suppression.md) | Learn why small groups are hidden in published reports |

Common commands (`make help` lists all):

```bash
make kaggle-load      # download the Kaggle dataset and load PostgreSQL
make pipeline-local   # transform → model → DuckDB → dashboard
make serve-dashboard  # view outputs/dashboard.html on :8000
make check            # lint, types, tests, bandit and radon
make airflow-up       # Airflow UI on :8080 (run from the host, not the container)
make airflow-smoke    # check the DAG loads and one task runs
```

## Repository layout

```
src/            pipeline stages, one module per stage; sql/ holds the PostgreSQL and DuckDB DDL
tests/          pytest unit tests; integration/ runs against the DuckDB warehouse
config/         database and Kaggle config; clients/ holds per-client column maps
airflow/        DAG, Dockerfile and compose file for local Airflow
.github/        CI, scheduled and reusable workflows, composite actions, helper scripts
.devcontainer/  dev container image, compose (app + db) and setup scripts
scripts/        sample data generator, local dashboard server
notebooks/      exploration notebooks, see notebooks/README.md
examples/       standalone concept scripts and SAS ↔ pandas comparisons
```

`data/` and `outputs/` are created at run time and are not committed.
