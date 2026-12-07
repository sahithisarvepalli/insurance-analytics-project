# Developer docs

| Doc                                    | Read it when you want to                                             |
| -------------------------------------- | -------------------------------------------------------------------- |
| [architecture.md](architecture.md)     | Understand the stages, tables, design decisions and known limits     |
| [setup.md](setup.md)                   | Run it locally: dev container, WSL, env vars, troubleshooting        |
| [orchestration.md](orchestration.md)   | Run it on a schedule: GitHub Actions and Airflow, plus the smoke test |
| [ci.md](ci.md)                         | Know what CI checks, what blocks a merge and what does not yet       |
| [reports.md](reports.md)               | Work on the Pages site, the service login or the local dashboard     |

Common commands (`make help` lists all):

```bash
make kaggle-load      # download the Kaggle dataset and load PostgreSQL
make pipeline-local   # transform → model → DuckDB → dashboard
make serve-dashboard  # view outputs/dashboard.html on :8000
make check            # lint, types, tests, bandit and radon
make airflow-up       # Airflow UI on :8080 (run from the host, not the container)
make airflow-smoke    # check the DAG loads and one task runs
```
