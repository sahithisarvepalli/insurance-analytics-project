# CI and quality gates

`ci-postgres.yml` runs on pull requests and pushes to `main` that touch code, tests, workflows,
dependencies, `airflow/` or the dev container compose file.

```
lint ──┬── etl ──────────────┬── coverage ── sonarcloud
       ├── client-analytics ─┘
       └── airflow-smoke
```

| Job | What it does | Blocks the merge? |
| --- | ------------ | ----------------- |
| `lint` | `ruff format --check`, `ruff check`, `mypy`, `bandit`, `radon` | Yes, except `pylint` (runs with `\|\| true`) |
| `etl` | Seeds 20 synthetic members and runs load → transform → model → warehouse, including `run_quality_checks` | Yes |
| `client-analytics` | The per-client matrix and report build, without deploying Pages | Yes |
| `airflow-smoke` | Starts the dev container `db` and Airflow, then runs the [smoke test](orchestration.md#smoke-test-does-the-setup-work) | Yes |
| `coverage` | `pytest` against PostgreSQL, writes `coverage.xml` and `junit-report.xml` | On test failures; there is no minimum coverage |
| `sonarcloud` | Uploads coverage, pylint and bandit reports to SonarCloud | SonarCloud reports its quality gate as a separate PR check |

Run the same checks locally with `make check` (lint, types, tests, bandit and radon) or
`make format` to auto-fix formatting. Pre-commit hooks run ruff on each commit.

## Gaps

- `pylint` and the SonarCloud report generation are non-blocking.
- No `--cov-fail-under`, so coverage can drop without failing CI.
- The warehouse checks stop a bad run, but there is no source → PostgreSQL → DuckDB reconciliation gate.

## SonarCloud notes

- Automatic Analysis must stay **off** in SonarCloud (Administration → Analysis Method), because CI
  uploads the reports.
- A new source folder must be added to `sonar.sources` in `sonar-project.properties`.
- Checkout uses `fetch-depth: 0` so SonarCloud can see git history for new-code detection.
