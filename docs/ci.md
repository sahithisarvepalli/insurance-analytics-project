# CI

`ci-postgres.yml` runs on every pull request to `main`. It also runs on pushes to `main` that change
code, tests, `config/`, dependencies, workflows, `airflow/` or the dev container compose file.

```
lint ──┬── client-analytics ── coverage ── sonarcloud
       └── airflow-smoke
```

| Job | What it does |
| --- | ------------ |
| `lint` | `gitleaks` over the whole git history, then `ruff`, `pylint`, `mypy`, `bandit`, `radon` |
| `client-analytics` | Loads each client's sample file from `tests/fixtures/clients/` through its YAML column map, then runs every stage, including the warehouse checks. Does not deploy the site |
| `airflow-smoke` | Starts Airflow and runs the [smoke test](orchestration.md#smoke-test-does-the-setup-work) |
| `coverage` | Runs `pytest` against PostgreSQL. Fails below 92% coverage |
| `sonarcloud` | Sends coverage, pylint and bandit results to SonarCloud, which posts its quality gate as a separate check. Skipped for Dependabot, which gets no secrets |

Raise the coverage floor as coverage grows. Do not lower it to get a PR through.

## Run the checks locally

```bash
make format                               # fix formatting and simple lint errors
make lint quality test                    # ruff, pylint, bandit, radon, pytest
mypy src
```

Pre-commit runs gitleaks, ruff, bandit, docformatter and basic file checks on each commit.

## Gaps

- **Checks do not block a merge.** The `main` ruleset has no required status checks. CI runs on every PR,
  so `lint`, `coverage` and `airflow-smoke` can be required.
- **`make check` fails.** It uses `mypy --strict`, which reports errors that CI's plain `mypy src` does
  not. Use the commands above.
- **`pylint` covers `src/` only.** `tests/` is checked by ruff alone.

## Actions and permissions

- Actions are pinned by commit, with the version in a comment. Dependabot proposes updates in one PR a
  month (`.github/dependabot.yml`).
- Workflows are read-only. A job that needs more, such as the Pages deploy, asks for it itself.
- Pass each secret by name. CI passes none to `client-analytics.yml`, because sample files need none.

## SonarCloud

- Keep Automatic Analysis **off** (Administration → Analysis Method), because CI uploads the results.
- Add any new source folder to `sonar.sources` in `sonar-project.properties`.

## Releases

Run **Manual Release** (`release.yml`) from the Actions tab. It tags the next patch version, and
GitHub writes the release notes from the pull requests merged since the last tag.
