# CI

`ci-postgres.yml` runs on every pull request to `main`. It also runs on pushes to `main` that change
code, tests, `config/`, dependencies, workflows, `airflow/` or the dev container compose file.

```
lint ──┬── client-analytics ── coverage ── sonarcloud
       └── airflow-smoke
pr-title
```

| Job | What it does |
| --- | ------------ |
| `lint` | `gitleaks` over the whole git history, `make lock-check`, then `ruff`, `pylint`, `mypy`, `bandit`, `radon` |
| `client-analytics` | Loads each client's sample file from `tests/fixtures/clients/` through its YAML column map, then runs every stage, including the warehouse checks. Does not deploy the site |
| `airflow-smoke` | Starts Airflow and runs the [smoke test](orchestration.md#smoke-test-does-the-setup-work) |
| `pr-title` | Checks that the pull request title is a Conventional Commit. After you fix a title, re-run the job |
| `coverage` | Runs `pytest` against PostgreSQL. Fails below 95% coverage |
| `sonarcloud` | Sends coverage, pylint and bandit results to SonarCloud, which posts its quality gate as a separate check. Skipped for Dependabot, which gets no secrets |

The `main` ruleset requires one check, `CI Status`. It fails when any job in its `needs` list fails or is
cancelled: every job above except `sonarcloud`. To make a new job required, add it to that list.

Raise the coverage floor as coverage grows. Do not lower it to get a PR through.

## Run the checks locally

```bash
make format                               # fix formatting and simple lint errors
make check                                # ruff, pylint, mypy, pytest, bandit, radon
```

Pre-commit runs gitleaks, ruff, bandit, docformatter and basic file checks on each commit.

## Gaps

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

1. Run **Release** (`release.yml`) from the Actions tab on `main`. Leave **bump** on `auto`, or pick
   `patch`, `minor` or `major`. It stops if the last CI run on `main` failed or a draft is open.
2. Open the draft it links to and select **Publish release**. That creates the tag.

`cliff.toml` turns the titles of the merged pull requests into the notes and the version.
The `pr-title` job checks each title:

| Title | Section | Version |
| --- | --- | --- |
| `feat!:`, `fix!:` or any type with `!` | Breaking Changes | major, or minor before `v1.0.0` |
| `feat:` | Features | minor |
| `fix:` | Bug Fixes | patch |
| `perf:` | Performance | patch |
| `refactor:` | Refactoring | patch |
| `docs:` | Documentation | patch |
| `test:`, `ci:`, `build:`, `chore:`, `style:` | Maintenance | patch |
| `revert:` | Other Changes | patch |

Merge with **Create a merge commit** or **Squash and merge**. **Rebase and merge** leaves the pull
request out of the notes. A squash of a single commit uses that commit's subject, not the title.

Preview the notes with `pipx run git-cliff==2.14.2 --unreleased --bump`.
