"""Rerunning the pipeline for the same run date gives the same files.

This is the "done when" check for backlog task #2: two runs with the same
``--run-date`` on different days produce byte-identical CSVs, the same model
metrics and the same warehouse tables. Needs the seeded Postgres used by CI.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import duckdb
import pandas as pd
import pytest

from src.dw_load import run_dw_load
from src.model import run_model
from src.transform import run_transform

_RUN_DATE = "2026-12-08"
_FILES = [
    "kpis.csv",
    "monthly.csv",
    "paid_to_billed.csv",
    "network_summary.csv",
    "diagnosis_summary.csv",
    "model_metrics.csv",
]
_TABLES = ["dim_member", "dim_provider", "dim_date", "fact_claims", "summary_kpis"]


def _run_on(today: str, out: Path) -> None:
    """Run transform → model → DW load as if the clock said *today*."""
    with patch("src.run_date._today", return_value=pd.Timestamp(today)):
        run_transform(output_dir=str(out), run_date=_RUN_DATE)
        run_model(output_dir=str(out), run_date=_RUN_DATE)
        run_dw_load(
            str(out / "dw.duckdb"),
            report_dir=str(out / "reports"),
            output_dir=str(out),
            run_date=_RUN_DATE,
        )


def _table(path: Path, table: str) -> pd.DataFrame:
    conn = duckdb.connect(str(path), read_only=True)
    try:
        df = conn.execute(f"SELECT * FROM {table}").df()  # noqa: S608
    finally:
        conn.close()
    return df.sort_values(list(df.columns)).reset_index(drop=True)


@pytest.mark.integration
def test_same_run_date_on_different_days_gives_identical_outputs(tmp_path):
    first, second = tmp_path / "run_dec_08", tmp_path / "run_dec_10"
    _run_on("2026-12-08", first)
    _run_on("2027-03-01", second)

    for name in _FILES:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name
    for table in _TABLES:
        pd.testing.assert_frame_equal(
            _table(first / "dw.duckdb", table), _table(second / "dw.duckdb", table)
        )
