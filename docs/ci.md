# CI and quality gates

`ci-postgres.yml` runs on pull requests and pushes to `main` that touch code, tests, workflows,
dependencies, `airflow/` or the dev container compose file.

```
lint ──┬── etl ──────────────┬── coverage ── sonarcloud
       ├── client-analytics ─┘
       └── airflow-smoke
```

| Job | What it does | Fails the build? |
| --- | ------------ | ----------------- |
| `lint` | `ruff format --check`, `ruff check`, `pylint`, `mypy`, `bandit`, `radon` | Yes, on any message from any of them |
| `etl` | Seeds 20 synthetic members and runs load → transform → model → warehouse, including `run_quality_checks` | Yes |
| `client-analytics` | The per-client matrix and report build, without deploying Pages | Yes |
| `airflow-smoke` | Starts the dev container `db` and Airflow, then runs the [smoke test](orchestration.md#smoke-test-does-the-setup-work) | Yes |
| `coverage` | `pytest` against PostgreSQL, writes `coverage.xml` and `junit-report.xml` | Yes, on a failing test or coverage below 92% |
| `sonarcloud` | Uploads coverage, pylint and bandit reports to SonarCloud | SonarCloud reports its quality gate as a separate PR check |

Run the same checks locally with `make check` (lint, types, tests, bandit and radon) or
`make format` to auto-fix formatting. Pre-commit hooks run ruff on each commit.

The coverage floor is 92% (`--cov-fail-under=92` in the `coverage` job and `make test`). It was set
when `main` was at 93%. Raise it as coverage grows; do not lower it to get a PR through.

The SonarCloud job still builds its pylint and bandit reports with `--exit-zero`, because they are
inputs to SonarCloud, not gates. The `lint` job is the gate.

## Gaps

- A red build does not stop a merge on its own: the `main` ruleset has no required status checks.
  Add `lint`, `etl`, `client-analytics`, `airflow-smoke` and `coverage` as required checks in the
  repository's ruleset to make them blocking.
- `pylint` gates `src/` only. `tests/` and `examples/concepts/` still have a few pylint messages and are
  checked by ruff alone.
- The warehouse checks stop a bad run, but there is no source → PostgreSQL → DuckDB reconciliation gate.

## SonarCloud notes

- Automatic Analysis must stay **off** in SonarCloud (Administration → Analysis Method), because CI
  uploads the reports.
- A new source folder must be added to `sonar.sources` in `sonar-project.properties`.
- Checkout uses `fetch-depth: 0` so SonarCloud can see git history for new-code detection.
