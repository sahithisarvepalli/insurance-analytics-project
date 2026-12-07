#!/usr/bin/env bash
# Airflow smoke test: proves the local Airflow stack is wired up correctly.
#
#   Check A  the DAG file imports with no errors
#   Check B  one real task (run_transform_kpis) runs end to end, which proves the
#            repo mount, the pipeline venv (PIPELINE_PYTHON), the network path to
#            the "db" Postgres service, and write access to outputs/
#
# Needs: `make airflow-up` already running, and data in the project database.
# Used by CI (ci-postgres.yml, airflow-smoke job) and by `make airflow-smoke`.
# See docs/orchestration.md, "Smoke test: does the setup work?".

set -euo pipefail

COMPOSE_FILE=airflow/docker-compose-airflow.yml
DAG_ID=insurance_analytics_pipeline
TASK_ID=run_transform_kpis
export AIRFLOW_UID="${AIRFLOW_UID:-$(id -u)}"

in_scheduler() {
    docker compose -f "$COMPOSE_FILE" exec -T airflow-scheduler "$@"
}

echo "== Check A: DAG imports without errors"
# Check the output rather than the exit code, which differs between versions.
import_errors=$(in_scheduler airflow dags list-import-errors --output plain 2>&1) || true
if ! grep -q "No data found" <<<"$import_errors"; then
    echo "$import_errors"
    echo "FAIL: the DAG folder has import errors (see above)."
    exit 1
fi
if ! in_scheduler airflow dags list --output plain 2>&1 | grep -q "$DAG_ID"; then
    echo "FAIL: DAG '$DAG_ID' was not found."
    exit 1
fi
echo "PASS: $DAG_ID loads."

echo "== Check B: task $TASK_ID runs end to end"
# `airflow tasks test` runs one task now, without the scheduler, and does not
# record the run in Airflow's history.
task_log=$(in_scheduler airflow tasks test "$DAG_ID" "$TASK_ID" "$(date +%F)" 2>&1) || true
if ! grep -q "Marking task as SUCCESS" <<<"$task_log"; then
    echo "$task_log" | tail -40
    echo "FAIL: $TASK_ID did not succeed (task log above)."
    exit 1
fi
echo "PASS: $TASK_ID succeeded."
