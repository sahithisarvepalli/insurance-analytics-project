# Concepts

Each script shows one idea used in `src/`. Run them from the repo root, for example
`python examples/concepts/04_pandas_transform.py`.

| Script | Idea | Used in |
| ------ | ---- | ------- |
| `01_argparse_basics.py` | Command-line arguments (needs `--name` and `--age`) | Every `src` CLI |
| `02_csv_read_write.py` | CSV in and out with pandas | `transform.py` |
| `03_db_connection.py` | SQLAlchemy connection and queries (needs the DB) | `utils.py`, `load.py` |
| `04_pandas_transform.py` | Group and aggregate | `transform.py` |
| `05_synthetic_data.py` | Random test data with numpy | `scripts/generate_sample_data.py` |
| `06_ml_basics.py` | Logistic regression, top-10% label | `model.py` |
| `07_logging.py` | Log levels | All modules |
| `08_config_loading.py` | YAML with `${ENV}` expansion | `utils.py` |
| `09_excel_report.py` | Multi-sheet Excel | `report.py` |
| `10_testing_basics.py` | pytest (`python -m pytest examples/concepts/10_testing_basics.py`) | `tests/` |
| `11_date_handling.py` | Dates and ages | `dw_load.py` |
