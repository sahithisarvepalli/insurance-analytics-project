# Orchestration

The pipeline has two independent schedulers. They use different databases, so they do not conflict.

| | GitHub Actions | Airflow |
| --- | --- | --- |
| Where | GitHub's runners, throwaway PostgreSQL | Your machine, the dev container's `db` |
| Schedule | Daily 18:30 UTC (`scheduled-pipeline.yml`) | Daily 06:00 UTC (DAG default) |
| Output | Workflow artifacts and the Pages site | `outputs/` in the repo folder |

## GitHub Actions

`scheduled-pipeline.yml` calls two reusable workflows:

1. `run-pipeline.yml`: Kaggle ingest → transform → model → warehouse. Outputs are uploaded as
   `pipeline-outputs-<run>` (kept 30 days).
2. `client-analytics.yml`: the same stages once per client (matrix over `config/clients/`), then
   reports and the Pages deploy. See [reports.md](reports.md).

Repository secrets (Settings → Secrets and variables → Actions):

| Secret | Used for |
| ------ | -------- |
| `KAGGLE_USERNAME`, `KAGGLE_KEY` | Live Kaggle ingest |
| `DIAGNOSTICS_PASSKEY` | Encrypting the diagnostics view on the Pages site |
| `SONAR_TOKEN` | SonarCloud analysis in CI |

GitHub disables scheduled workflows in a public repo after 60 days without commits. If the site
says the figures are stale, open **Actions → Scheduled Pipeline → Enable workflow**, then **Run
workflow**.

## Airflow

The DAG is `airflow/dags/insurance_pipeline_dag.py`:

```
kaggle_ingest → [run_transform_kpis, run_ml_model] → load_duckdb_warehouse → generate_excel_report
```

Each task retries twice, 3 minutes apart. Failure emails are off until SMTP is configured.

Start it from a **host or WSL terminal** in the repo folder. The dev container has no Docker, so
`make airflow-up` does not work inside it. The dev container must be running, because Airflow joins
its Docker network to reach `db`.

```bash
make airflow-up     # first run builds the image; UI at http://localhost:8080 (admin / admin)
make airflow-logs   # tail the scheduler
make airflow-down   # stop; metadata and the admin user are kept
```

Why a separate Python: Airflow 2.10 needs SQLAlchemy 1.4 and the pipeline needs 2.x. `airflow/Dockerfile`
installs the pipeline packages into their own venv (`PIPELINE_PYTHON`) and every task runs with it.

### Smoke test: does the setup work?

```bash
make airflow-smoke   # after make airflow-up; about a minute, no Kaggle data needed
```

It runs `.github/scripts/airflow_smoke_test.sh`, which CI also runs in the `airflow-smoke` job of
`ci-postgres.yml`, so a change that breaks the DAG or the Airflow setup fails the PR.

| Check | Passing proves | If it fails, look at |
| ----- | -------------- | -------------------- |
| A: `airflow dags list-import-errors` is empty and the DAG is listed | `airflow/dags` is mounted and the DAG file imports | The error names the file and line |
| B: `airflow tasks test ... run_transform_kpis` ends in SUCCESS | The repo mount, the pipeline venv, the network path to `db`, and write access to `outputs/` | The task log above SUCCESS / FAILED |

`airflow tasks test` runs one task now, without the scheduler, and does not record it in Airflow's
history, so it is safe to repeat.

Not covered: `kaggle_ingest` (needs Kaggle data in `data/kaggle/`), retries, the schedule and
failure alerts.

### Troubleshooting

| Symptom | Fix |
| ------- | --- |
| DAG missing from the UI | `docker compose -f airflow/docker-compose-airflow.yml exec airflow-scheduler airflow dags list-import-errors` |
| `relation insurance.member does not exist` | Inside the dev container: `make db-init`, then load data |
| Change the schedule | Set `AIRFLOW_PIPELINE_SCHEDULE` (a cron string) in the scheduler's environment in `airflow/docker-compose-airflow.yml`, then `make airflow-down && make airflow-up` |
