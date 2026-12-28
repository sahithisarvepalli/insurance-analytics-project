# Orchestration

The pipeline has two independent schedulers with separate databases.

| | GitHub Actions | Airflow |
| --- | --- | --- |
| Runs on | GitHub's runners, throwaway PostgreSQL | Your machine, the dev container's `db` |
| Schedule | Daily 18:30 UTC; GitHub often starts it a few hours late | Daily 06:00 UTC |
| Data | All clients | The active dataset in `config/kaggle.yaml` |
| Output | The Pages site and each dashboard as an artifact | CSVs, warehouse and Excel report in `outputs/` |

## GitHub Actions

`scheduled-pipeline.yml` runs on the schedule, on demand, and when a push to `main` changes the site
code, a client config or the two pipeline workflows.

1. It calls `client-analytics.yml`: Kaggle ingest → transform → model → warehouse and checks → reports,
   one job per client. Then it builds the Pages site, which deploys only on `main`
   and only if the data or site code changed ([reports.md](reports.md)).
2. If a step fails, it opens an issue labelled `pipeline-failure`, or comments on the open one. The
   issue names the failed step and checks, and how to fix each. Nothing is deployed.
3. The next successful run closes the issue.

To refresh the site by hand, run **Scheduled Pipeline**. A manual run of `client-analytics.yml` never
deploys.

**Add a client to the nightly run:** add its YAML to `config/clients/` with a `kaggle_dataset`, then add
its ID to the `set-matrix` job and the `client` options in `client-analytics.yml`. CI also needs a small
made-up file in the client's layout, `tests/fixtures/clients/<client>.csv`. If the claims stop in the past, set `data_as_of` in the YAML: the
run uses it as `RUN_DATE`, so ages fit the claims. Check the licence first
([data-sources.md](data-sources.md#add-a-source)).

**Secrets** (Settings → Secrets and variables → Actions):

| Secret | Used for |
| ------ | -------- |
| `KAGGLE_USERNAME`, `KAGGLE_KEY` | Kaggle download |
| `SONAR_TOKEN` | SonarCloud analysis in CI |

GitHub disables schedules in a public repo after 60 days without activity. If the site says its figures
are stale, open **Actions → Scheduled Pipeline**, choose **Enable workflow**, then **Run workflow**.

## Airflow

The DAG is `insurance_analytics_pipeline` in `airflow/dags/insurance_pipeline_dag.py`:

```
kaggle_ingest → [run_transform_kpis, run_ml_model] → load_duckdb_warehouse → generate_excel_report
```

Each task retries twice, 3 minutes apart. Every task gets the run's logical date as `RUN_DATE`. Failure
emails are off, and the DAG does not build the HTML dashboard.

1. Start the dev container. Airflow uses its network to reach `db`.
2. Run `make kaggle-load` in the dev container. The Airflow containers have no Kaggle credentials, so
   `kaggle_ingest` reads the files cached in `data/kaggle/`.
3. From a **host or WSL terminal** (the dev container has no Docker):

   ```bash
   make airflow-up     # first run builds the image
   make airflow-logs   # follow the scheduler log
   make airflow-down   # stop; run history is kept
   ```

4. Open http://localhost:8080 (`admin` / `admin`) and unpause the DAG.

Airflow 2.10 needs SQLAlchemy 1.4 and the pipeline needs 2.x, so `airflow/Dockerfile` installs the
pipeline packages in their own venv, and tasks run with that Python (`PIPELINE_PYTHON`).

### Smoke test: does the setup work?

```bash
make airflow-smoke   # after make airflow-up; needs data in the database, not Kaggle
```

CI runs the same script, `.github/scripts/airflow_smoke_test.sh`.

| Check | Proves | If it fails |
| ----- | ------ | ----------- |
| A: the DAG is listed with no import errors | `airflow/dags` is mounted and the DAG file imports | The error names the file and line |
| B: `run_transform_kpis` succeeds | The repo mount, pipeline venv, database connection and write access to `outputs/` work | Read the task log it prints |

It does not cover `kaggle_ingest`, retries, the schedule or failure alerts.

### Troubleshooting

| Symptom | Fix |
| ------- | --- |
| DAG missing from the UI | `docker compose -f airflow/docker-compose-airflow.yml exec airflow-scheduler airflow dags list-import-errors` |
| `kaggle_ingest` fails with "Kaggle credentials not found" | Run `make kaggle-load` in the dev container to fill `data/kaggle/` |
| Schedule needs changing | Set `AIRFLOW_PIPELINE_SCHEDULE` (a cron string) under `environment` in `airflow/docker-compose-airflow.yml`, then restart with `make airflow-down && make airflow-up` |
