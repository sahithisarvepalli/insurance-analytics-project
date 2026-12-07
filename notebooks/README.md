# Notebooks

| Notebook | What it does | Needs |
| -------- | ------------ | ----- |
| `myfirst.ipynb` | Connects to PostgreSQL and explores the claims tables | `make kaggle-load` |
| `dw_sample_queries.ipynb` | Analytical SQL against `outputs/insurance_dw.duckdb` | `make pipeline-local` |

Open them in VS Code with the Python 3.11 kernel, or run `make run-jupyterlab` for JupyterLab on
port 8888. Clear outputs before committing, and move reusable code into `src/`.
