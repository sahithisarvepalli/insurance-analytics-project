# CLAUDE.md

Insurance claims pipeline: CSV → PostgreSQL → KPIs and model → DuckDB → Excel, HTML and a public Pages
site. Python 3.11. GitHub Actions runs it every night.

## Where Things Go

| Path | Holds | Rule |
| --- | --- | --- |
| `src/` | One module per stage, run as `python -m src.<stage>` | Shared code goes in `utils.py`, `run_date.py`, `paths.py`, `privacy.py`, `source_data.py` or `file_contract.py` |
| `src/sql/` | PostgreSQL and DuckDB tables | The only place tables are defined |
| `config/clients/` | One YAML column map per client | A new client layout is config, not code |
| `tests/` | pytest; `integration/` tests the warehouse | |
| `.github/` | Workflows, composite actions, helper scripts | Read `docs/ci.md` first |
| `airflow/` | Local Airflow only | GitHub Actions is the real schedule |
| `docs/` | One topic per file | The README links here; keep detail out of it |
| `notebooks/` | Sample SQL for the warehouse | `src/` never imports from it |

`data/` and `outputs/` are created at run time. Never commit them.

## Commands

```bash
python .github/scripts/seed_test_db.py   # sample claims; replaces all data in the database
make pipeline-local                      # KPIs → model → warehouse → dashboard
make format                              # fix formatting
make lint quality test && mypy src       # lint, security, tests, types
```

Tests need PostgreSQL with the sample claims loaded. `make check` runs lint, types, tests and security.

## Code Rules

- Never read the clock for a business date. Use `src/run_date.py`, so reruns match.
- Pass command-line paths through `safe_path()`.
- Published output hides groups under 11 claims. Use `suppress_small_groups()`.
- Fail loudly on bad data. Never fill in or cut a value to make a load pass.
- A column the source lacks stays empty, and reports leave it out (`src/source_data.py`).
- Warehouse changes stay inside the one transaction, and the quality checks run before the commit.
- After changing a `requirements*.txt` file, run `make lock` and commit `requirements-lock.txt`.
- Never lower the 95% coverage floor or add `|| true` to a check.
- Test edge cases and real regressions. Skip tests that only repeat the code.

## Docs

- Write what the code does today. Planned work goes only in the roadmap in `docs/vision.md`.
- Change the doc in the same PR as the behaviour it describes.
- Use short, plain sentences, with commands and paths instead of explanation.
- `docs/architecture.md` lists the known limits. Remove one when you fix it.

## Git and PRs

- Branch from `main`: `feat/`, `fix/`, `refactor/` or `docs/` plus a short topic. No `claude/` prefix and
  no session IDs.
- Commit subjects follow Conventional Commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`.
- PR titles follow the same rule. They become the release notes and set the version (`docs/ci.md`).
- PR descriptions are short **Before** and **After** bullets.
- No AI attribution, generated-by footers or chat links in commits or PRs.
- Never push to `main` or merge a PR. The owner reviews and merges.
- Hand over when the checks above and CI are green.

## Public Repo

No real client data, employer or client names, secrets or personal notes. Secrets live in GitHub
Actions secrets.

## Skills

- `insurance-data-analytics`: change a pipeline stage, or add a KPI, client or dataset.
- `postgres-schema-expert`: change or query the PostgreSQL tables.
- `automation-ci-helper`: change or debug CI, the nightly run or Airflow.
