---
name: automation-ci-helper
description: Use when changing or debugging GitHub Actions workflows, the Airflow DAG, the Makefile or pre-commit hooks in insurance-analytics-project, when CI or the nightly run fails, or when adding a client to the nightly run.
---

# Automation and CI

Read the doc for the part you are changing. Update it in the same PR.

| Part | Files | Doc |
| ---- | ----- | --- |
| CI | `.github/workflows/ci-postgres.yml`, `run-pipeline.yml` | [ci.md](../../../docs/ci.md) |
| Nightly run | `.github/workflows/scheduled-pipeline.yml`, `client-analytics.yml` | [orchestration.md](../../../docs/orchestration.md) |
| Pages site | `client-analytics.yml`, `src/build_pages.py` | [reports.md](../../../docs/reports.md) |
| Airflow | `airflow/` | [orchestration.md](../../../docs/orchestration.md#airflow) |

## Where a change goes

- Setup shared by jobs: `.github/actions/setup-python-env`.
- `client-analytics.yml` runs in both CI (sample claims) and the nightly run (Kaggle data). A new
  per-client step goes there, so CI tests it first.
- `run-pipeline.yml` serves only the CI `etl` job.
- A new Python package goes in the matching `requirements*.txt`; `pyproject.toml` reads those files.

## Rules

- Renaming a step in `client-analytics.yml` means updating `STEP_FIXES` in `src/pipeline_alert.py`,
  which looks up fixes by step name.
- A source file that changes how the site looks must be in `SITE_SOURCES` in `src/build_pages.py` and in
  the `push` paths of `scheduled-pipeline.yml`. Otherwise the change is not deployed.
- Keep `permissions` read-only at the top of a workflow. Give a job only what it needs.
- Pass input values and names to scripts through `env`, not inside `run` text.
- Never run `client-analytics.yml` by hand on `main` with default inputs. It would publish sample data.
- Never hide a failure with `|| true` or `continue-on-error` in a gate, or lower the coverage floor.
- Airflow tasks run with `PIPELINE_PYTHON`. Do not install pipeline packages into Airflow's own Python.

## Debug a failure

| Failure | Do this |
| ------- | ------- |
| `ruff format --check` | `make format` |
| `mypy` | Run `mypy src`. `make check-types` adds `--strict`, which CI does not use and which fails |
| `pylint` or `bandit` | `make lint quality`. Fix the code before adding a disable comment |
| Coverage below 92% | Add tests for the uncovered lines `make test` prints |
| `client-analytics` | Seed the database, then run the failing `python -m src.<stage>` locally |
| `airflow-smoke` | On a machine with Docker and the dev container running: `make airflow-up airflow-smoke` |
| Nightly run | Start from the open `pipeline-failure` issue. It names the step and the fix |
