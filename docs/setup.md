# Setup

## Dev container (recommended)

You need Docker and VS Code with the Dev Containers extension.

1. Clone the repo. On Windows, clone into the WSL filesystem (`~/projects/...`), not `/mnt/c/...`.
2. Open the folder in VS Code and choose **Reopen in Container**. The first build takes a few minutes.
3. Run `make pipeline-local`, then `make serve-dashboard`.

The container has Python 3.11 with all dependencies, PostgreSQL 15, the pre-commit hooks and 20 sample
claims. The database host inside it is `db`, not `localhost`.

## Without the dev container

You need Python 3.11, Docker and `make`.

```bash
python -m venv .venv && source .venv/bin/activate
make install

docker run -d --name insurdb -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=insurdb -p 5432:5432 postgres:15
cp .env.example .env
set -a; source .env; set +a                # the code does not read .env by itself

python .github/scripts/seed_test_db.py     # sample claims
make pipeline-local
```

Without `DATABASE_URL`, the code uses `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASS` and `DB_NAME`, then the
defaults in `config/db.yaml`. `make db-init` and `make db-reset` need `psql` and a `DATABASE_URL` that
starts with `postgresql://`, not `postgresql+psycopg2://`.

## Load data

Every load replaces all data in the `insurance` schema.

**Kaggle.** Set `KAGGLE_USERNAME` and `KAGGLE_KEY`, or put `kaggle.json` in `~/.kaggle/`. The download
is cached in `data/kaggle/`, so later loads need no credentials.

```bash
make kaggle-load     # 1,338 claims
make pipeline-local
```

**All clients**, using the same Kaggle datasets as the live site:

```bash
make pipeline-all    # writes one folder per client in outputs/
```

**A client CSV.** Save it at the path in the client's YAML, for example `data/clients/client_b/claims.csv`:

```bash
make pipeline-client CLIENT_CONFIG=config/clients/client_b.yaml CLIENT_ID=client_b CLIENT_NAME="MedTrust Group"
```

For a new layout, copy a file in `config/clients/` and change `column_map`. Check the
[client file rules](architecture.md#client-file-rules) and [known limits](architecture.md#known-limits)
first.

## Rerun a past date

Ages, age bands and the date dimension use the run date, which is today by default. To rebuild a past
day's files:

```bash
RUN_DATE=2026-12-08 make pipeline-local    # or --run-date 2026-12-08 on one stage
```

Loading turns ages into birth dates, so set the same `RUN_DATE` on `make kaggle-load` or on `src.load`.

`make pipeline-client` and CI use a client's `data_as_of` instead of today when its YAML has one, so
client_c's 2009 claims are aged on 2009-12-31. `RUN_DATE=...` still wins.

## Tests

```bash
make test                         # all tests; fails below 95% coverage
pytest tests/integration -v       # warehouse tests only
```

Lint and type checks: [ci.md](ci.md#run-the-checks-locally).

## Dependencies

`pyproject.toml` reads the requirement files, so `pip install -e .[extra]` and `pip install -r` match.

| File | Extra | For |
| ---- | ----- | --- |
| `requirements.txt` | core | The pipeline in `src/` |
| `requirements-dev.txt` | `[dev]` | pytest, linters, pre-commit, notebook kernel |
| `requirements-dashboard.txt` | `[dashboard]` | plotly, for the HTML dashboard |
| `requirements-notebooks.txt` | `[notebooks]` | JupyterLab (`make run-jupyterlab`) |

These files hold version ranges. `requirements-lock.txt` holds the exact version of every package, and CI,
the dev container, Airflow and `make install` all install from it.

```bash
make lock            # after changing a requirements file; keeps the other versions
make lock-upgrade    # move every package to its newest allowed version
```

Both need `uv`, which `make install` installs. Commit the lock file with the change: CI fails if the two
do not match.

## Troubleshooting

| Symptom | Fix |
| ------- | --- |
| Container start fails with "unexpected end of parent stream" | `~/.gitconfig` on the host is a directory. `.devcontainer/pre-init.sh` stops the start and prints the commands that fix it. |
| Rebuild fails with exit code 1 on WSL | Move the repo out of `/mnt/c`, and turn on WSL integration in Docker Desktop (Settings → Resources). |
| "Database initialization failed" on first build | PostgreSQL was not ready. In the container, run `bash .devcontainer/init-db.sh`. |
| `relation insurance.member does not exist` | No data is loaded. See [Load data](#load-data). |
| Connection refused | Check `echo $DATABASE_URL` and `pg_isready -h db` (`-h localhost` outside the container). |
| Dashboard says "Not shown" | Groups under 11 claims are hidden, and so are reports the source file has [no data for](reports.md#missing-columns). |
| `fact_claims` amounts are `DOUBLE` in an old warehouse file | A file built before amounts became `DECIMAL(12,2)` keeps its old types. Delete `outputs/insurance_dw.duckdb` and run `make dw-load`. |
| `make serve-dashboard` lists clients instead of one dashboard | `outputs/` has client folders. Open `outputs/dashboard.html` directly, or remove them. |
| Every file shows as changed in git | `git config core.autocrlf input` and `git config core.fileMode false` |
| Port 8888 or 8080 in use | `jupyter lab --port=8890`, or change the host port in `airflow/docker-compose-airflow.yml`. |

The SonarQube MCP server in `.vscode/mcp.json` runs through `docker run`, so VS Code must be able to
reach Docker. It asks for a SonarQube Cloud user token on first start.
