# ⚙️ Orchestration

> **Concept:** *Orchestration* means automatically scheduling and running your pipeline on a timer — so it runs every day without you manually typing commands. This project has two independent ways to do this.

---

## 🔀 Two Ways to Run the Pipeline

```
┌────────────────────────────────┐   ┌────────────────────────────────┐
│         🌀 Airflow             │   │      ☁️ GitHub Actions          │
│   (runs on YOUR machine)       │   │   (runs on GitHub's cloud)      │
│                                │   │                                 │
│  • Visual UI at localhost:8080 │   │  • Triggered by schedule/push   │
│  • See task logs in browser    │   │  • No extra setup needed        │
│  • Re-run failed tasks easily  │   │  • Outputs saved as artifacts   │
│  • Self-hosted, free           │   │  • Free (public repos)          │
└────────────────────────────────┘   └────────────────────────────────┘
         ↓ local Postgres                    ↓ throwaway Postgres
         (different DBs — no conflict)
```

> 💡 They are completely independent. You can use one, both, or neither.

---

## 🌀 Airflow — Local Setup

Apache Airflow is **free and open-source** (no sign-up required).

### Quick Start

```bash
# 1. Open the repo in the dev container (VS Code: Reopen in Container).
#    It runs the project database ("db") that Airflow's tasks write to.

# 2. From a WSL / host terminal in the repo folder (NOT inside the dev
#    container, which has no Docker), start Airflow:
make airflow-up
#    The first run builds the image (a few minutes). Later runs are quick.

# 3. Open http://localhost:8080
#    Username: admin  |  Password: admin
```

### Smoke test: does the setup work?

Run this after `make airflow-up`, in the same WSL terminal, from the repo folder.
It takes about a minute and does not need Kaggle data.

The short way is `make airflow-smoke`, which runs both checks below and prints
PASS or FAIL. CI runs the same script in the `airflow-smoke` job of
`ci-postgres.yml`, so a pull request that breaks the DAG or the Airflow setup
goes red before it can be merged.

```bash
export AIRFLOW_UID=$(id -u)
F=airflow/docker-compose-airflow.yml

# Check A: the DAG file loads
docker compose -f $F exec airflow-scheduler airflow dags list-import-errors
#   Expected: "No data found" (meaning no import errors)

# Check B: one real task runs end to end
docker compose -f $F exec airflow-scheduler \
  airflow tasks test insurance_analytics_pipeline run_transform_kpis 2026-12-07
#   Expected near the end: "Marking task as SUCCESS"
```

`airflow tasks test` runs a single task right now, in the scheduler container,
without the scheduler and without recording the run in Airflow's history. That
makes it a safe check you can repeat as often as you like.

**What each check proves**

| Check | If it passes, this works | If it fails, look at |
| ----- | ------------------------ | -------------------- |
| `make airflow-up` finishes | The Airflow image builds, its own metadata database starts, and `airflow-init` creates the admin user | `docker compose -f $F logs airflow-init` |
| A: no import errors | Airflow can read `airflow/dags/insurance_pipeline_dag.py` (the `airflow/dags` folder is mounted and the Python in it is valid) | The error text names the file and line |
| B: task SUCCESS | 1. The repo is mounted at `/workspaces/insurance-analytics-project`.<br>2. The pipeline's own Python (`PIPELINE_PYTHON`, a separate venv in the image) has pandas, SQLAlchemy 2 and the other packages.<br>3. Airflow is on the dev container's Docker network, so the task can reach the `db` Postgres service.<br>4. The task can write to `outputs/` as your user. | The task log printed above `SUCCESS` / `FAILED` |
| UI login at :8080 | The webserver is healthy | `docker compose -f $F logs airflow-webserver` |

Why the separate Python: Airflow 2.10 needs SQLAlchemy 1.4, while the pipeline
in `src/` needs SQLAlchemy 2.x. They cannot share one environment, so the image
(`airflow/Dockerfile`) installs the pipeline packages into their own venv and
the DAG runs every task with that Python.

What the smoke test does **not** cover: the `kaggle_ingest` task (it needs
Kaggle data cached in `data/kaggle/` from an earlier `make kaggle-load`),
retries, the schedule, and failure alerts.

### Running the Pipeline

```
① Click "insurance_analytics_pipeline" in the DAG list
② Click ▶ Trigger DAG (top right)
③ Watch tasks go green:
   kaggle_ingest → [transform + ml_model] → load_duckdb_warehouse → generate_excel_report
④ Click any task → Log tab to see output
```

### Stop Airflow

```bash
make airflow-down   # frees the memory; your data and admin user are kept
```

### Airflow UI at a Glance

| View | What you see |
|------|-------------|
| **DAGs list** | All DAGs, schedule, last run status |
| **Graph** | Visual dependency graph of tasks |
| **Grid** | History of all runs (🟢 success / 🔴 fail) |
| **Task → Log** | Full stdout/stderr for any task |

---

## ☁️ GitHub Actions — Cloud Schedule

The file `.github/workflows/scheduled-pipeline.yml` runs the pipeline automatically on GitHub's servers **every day at 06:30 UTC**.

### One-time Setup

1. Go to **GitHub → your repo → Settings → Secrets and variables → Actions**
2. Add two secrets:

| Secret | Where to get it |
|--------|----------------|
| `KAGGLE_USERNAME` | Your Kaggle username |
| `KAGGLE_KEY` | Kaggle → Account → API → Create New Token |

3. Go to **Actions tab** → click **"Scheduled Pipeline"** → **Run workflow** (first manual trigger)

### Downloading Outputs

After each run: **workflow run page → Artifacts** → download `pipeline-outputs-<run_number>`

Contains: `kpis.csv`, `monthly.csv`, `loss_ratio.csv`, `network_summary.csv`, `diagnosis_summary.csv`, `model_metrics.txt`, `insurance_dw.duckdb`, `insurance_summary.xlsx`

---

## 🛠️ Troubleshooting

<details>
<summary>❌ Port 8080 already in use</summary>

```bash
lsof -i :8080   # find what's using it
# Then change ports in docker-compose-airflow.yml: "9090:8080"
```
</details>

<details>
<summary>❌ DAG not showing in Airflow UI</summary>

```bash
# Check for Python errors in the DAG file
docker exec -it airflow-airflow-scheduler-1 python /opt/airflow/dags/insurance_pipeline_dag.py
# Force rescan
docker exec -it airflow-airflow-scheduler-1 airflow dags reserialize
```
</details>

<details>
<summary>❌ "relation insurance.member does not exist"</summary>

The analytics DB needs its schema set up first:

```bash
# Inside the dev container terminal
psql "$DATABASE_URL" -f src/sql/ddl_create_tables.sql
```
</details>

<details>
<summary>🕐 Change the schedule</summary>

Edit `AIRFLOW_PIPELINE_SCHEDULE` in `airflow/docker-compose-airflow.yml`:

| Cron | Meaning |
|------|---------|
| `0 6 * * *` | Daily at 06:00 UTC |
| `0 6 * * 1-5` | Weekdays only |
| `0 */6 * * *` | Every 6 hours |

Restart: `docker compose -f docker-compose-airflow.yml restart airflow-scheduler`
</details>
