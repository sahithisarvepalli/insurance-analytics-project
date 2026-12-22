# CI

`ci-postgres.yml` runs on pull requests to `main` and pushes to it that change code, tests,
`config/`, dependencies, workflows, `airflow/` or the dev container compose file. Changes to docs alone
do not start it.

```
lint ──┬── etl ──────────────┬── coverage ── sonarcloud
       ├── client-analytics ─┘
       └── airflow-smoke
```

| Job | What it does |
| --- | ------------ |
| `lint` | `ruff`, `pylint`, `mypy`, `bandit`, `radon` |
| `etl` | Loads the sample claims, then runs transform → model → Excel report |
| `client-analytics` | Runs every stage for each client on the sample claims, including the warehouse checks. Does not deploy the site |
| `airflow-smoke` | Starts Airflow and runs the [smoke test](orchestration.md#smoke-test-does-the-setup-work) |
| `coverage` | Runs `pytest` against PostgreSQL. Fails below 92% coverage |
| `sonarcloud` | Sends coverage, pylint and bandit results to SonarCloud, which posts its quality gate as a separate check |

Raise the coverage floor as coverage grows. Do not lower it to get a PR through.

## Run the checks locally

```bash
make format                               # fix formatting and simple lint errors
make lint quality test                    # ruff, pylint, bandit, radon, pytest
mypy src
```

Pre-commit runs ruff, bandit, docformatter and basic file checks on each commit.

## Gaps

- **Checks do not block a merge.** The `main` ruleset has no required status checks. Before adding them,
  note that a PR that skips this workflow, such as a docs-only PR, would wait for them forever.
- **`make check` fails.** It uses `mypy --strict`, which reports errors that CI's plain `mypy src` does
  not. Use the commands above.
- **`pylint` covers `src/` only.** `tests/` is checked by ruff alone.

## SonarCloud

- Keep Automatic Analysis **off** (Administration → Analysis Method), because CI uploads the results.
- Add any new source folder to `sonar.sources` in `sonar-project.properties`.

## Releases

Run **Manual Release** (`release.yml`) from the Actions tab. It tags the next patch version and writes
release notes from the commit subjects since the last tag.
