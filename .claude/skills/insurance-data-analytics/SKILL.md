---
name: insurance-data-analytics
description: Use when changing how insurance-analytics-project loads, transforms, models or reports claims data, such as adding a KPI, a client, a dataset or a dashboard chart, or when running the pipeline locally.
---

# Claims pipeline

Read [architecture.md](../../../docs/architecture.md) for the stages, tables, client file rules and known
limits. Read [setup.md](../../../docs/setup.md) to run it.

## Run it without Kaggle

```bash
python .github/scripts/seed_test_db.py    # replaces all data in the insurance schema
make pipeline-local
```

## Rules

- Get the database engine from `src.utils.get_engine()`. Never build a URL in a module.
- Never read the clock for a business date. Use `resolve_run_date()` and `age_on()` from
  `src/run_date.py`, so reruns match.
- Pass every command-line path through `safe_path()` from `src/paths.py`.
- Anything shown on the dashboard or in the run summary goes through `suppress_small_groups()` from
  `src/privacy.py`. The CSVs keep every group.
- Give `to_sql` the engine, not an open connection, as `load.py` does.
- Open the warehouse with `read_only=True` when you only query it.
- Pass `observed=True` when grouping by `age_band`, or empty bands appear.
- Never commit `data/` or `outputs/`.

## Add a KPI output

1. Write the CSV in `src/transform.py`.
2. `src/dw_load.py`: load it in `load_summaries()` if the warehouse needs it.
3. `src/report.py`: add it to `_load_outputs()`, `_SHEET_MAP` and `_VALIDATORS`.
4. `src/generate_html_report.py`: add the chart to `_TABS` and `_CSV_TABS`, with small groups suppressed.
   If one source column is its subject, add it to `_SUBJECT` in `src/source_data.py`.
5. `src/build_pages.py`: add the file to `_TRANSFORM_FILES`.
6. Add tests, and update the stage table in `docs/architecture.md`.

## Add a client or dataset

- **Client CSV:** copy a file in `config/clients/` and edit `column_map`. The config cannot set
  default values. Map an age column, and use numeric member IDs unless there is a members file.
- **Kaggle dataset:** add it under `datasets` in `config/kaggle.yaml`, then load it with
  `python -m src.load --kaggle-dataset <name>`. Columns the source lacks stay empty, and reports
  that need them are left out ([reports.md](../../../docs/reports.md#missing-columns)).
- **Nightly run:** follow "Add a client to the nightly run" in
  [orchestration.md](../../../docs/orchestration.md#github-actions).
