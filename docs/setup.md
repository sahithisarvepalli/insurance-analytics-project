# Setup

You need Docker, VS Code with the Dev Containers extension, and a Kaggle API token.

## Dev container (recommended)

1. On Windows, clone into the WSL filesystem (`~/projects/...`), not `/mnt/c/...`. Or use
   **Dev Containers: Clone Repository in Container Volume** and skip the clone.
2. Open the folder and choose **Reopen in Container**. The first build takes a few minutes.
3. Set `KAGGLE_USERNAME` and `KAGGLE_KEY` (or put `kaggle.json` in `~/.kaggle/`).
4. Run `make kaggle-load`, then `make pipeline-local`.

The container gives you Python 3.11 with all dependencies baked into the image, PostgreSQL 15 as
the `db` service, pre-commit hooks and the schema. Inside the container the database host is `db`,
not `localhost`: `DATABASE_URL=postgresql://postgres:postgres@db:5432/insurdb`.

## Without the dev container

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .[dev,dashboard]

docker run -d --name insurdb -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=insurdb -p 5432:5432 postgres:15
cp .env.example .env    # sets DATABASE_URL for localhost

make db-init && make kaggle-load && make pipeline-local
```

If `DATABASE_URL` is not set, the code builds it from `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASS` and
`DB_NAME` (defaults: `localhost`, `5432`, `postgres`, `postgres`, `insurdb`).

## Dependencies

`pyproject.toml` reads the requirement files, so `pip install -e .[extra]` and `pip install -r` match.

| File                         | Extra         | For                                       |
| ---------------------------- | ------------- | ----------------------------------------- |
| `requirements.txt`           | core          | The pipeline in `src/`                    |
| `requirements-dev.txt`       | `[dev]`       | pytest, linters, pre-commit, Jupyter kernel |
| `requirements-dashboard.txt` | `[dashboard]` | plotly for the HTML dashboard             |
| `requirements-notebooks.txt` | `[notebooks]` | JupyterLab (`make run-jupyterlab`)        |

## Tests

```bash
make test                         # all tests with coverage, needs PostgreSQL
pytest tests/integration -v       # warehouse tests only
```

## Troubleshooting

| Symptom | Fix |
| ------- | --- |
| Container start fails with "unexpected end of parent stream" | Host `~/.gitconfig` is a directory. `.devcontainer/pre-init.sh` replaces it with a file before each start; if it still fails, run `rm -rf ~/.gitconfig && touch ~/.gitconfig` on the host and rebuild. |
| Rebuild fails with exit code 1 on WSL | Repo is on `/mnt/c`, or WSL integration is off in Docker Desktop (Settings → Resources → WSL Integration). Move the repo or use a container volume, then **Clean Up Dev Containers** and rebuild. |
| "DB initialization failed" on first build | PostgreSQL was not ready yet. Run `make setup` once inside the container. |
| Every file shows as changed in git | Line endings or file modes. Run `git config core.autocrlf input` and `git config core.fileMode false`. |
| Connection refused | Check `echo $DATABASE_URL` and `pg_isready -h db` (or `-h localhost` outside the container). |
| Dashboard is empty | Run `make pipeline-local`; it reads the CSVs in `outputs/`. |
| Port 8888 or 8080 in use | `jupyter lab --port=8890`, or change the host port in `airflow/docker-compose-airflow.yml`. |
| Disk full from old images | `docker system prune --volumes` on the host. |

The SonarQube MCP server in `.vscode/mcp.json` runs through `docker run`, so Docker must be
reachable from where VS Code runs it. It asks for a SonarQube Cloud user token on first start.
