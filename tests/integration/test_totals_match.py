"""Claim counts and paid totals must match between PostgreSQL, the CSVs and DuckDB."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
import pytest

from src.dw_load import QualityCheckError, run_dw_load
from src.transform import run_transform


@pytest.mark.integration
@pytest.mark.parametrize(("column", "change"), [("claims", -1), ("paid_total", 0.01)])
def test_load_stops_when_a_csv_does_not_add_up(tmp_path, column, change):
    out = str(tmp_path)
    run_transform(output_dir=out)
    monthly = pd.read_csv(tmp_path / "monthly.csv")
    monthly.loc[0, column] += change
    monthly.to_csv(tmp_path / "monthly.csv", index=False)

    with pytest.raises(QualityCheckError) as exc:
        run_dw_load(str(tmp_path / "dw.duckdb"), report_dir=out, output_dir=out)
    assert [f.split()[0] for f in exc.value.failures] == ["monthly.csv"]


@pytest.mark.integration
def test_claims_without_region_or_network_stay_in_every_output(tmp_path):
    real_read_sql = pd.read_sql

    def with_blanks(*args, **kwargs):
        df = real_read_sql(*args, **kwargs)
        if "in_network" not in df:  # the chronic condition query
            return df
        df["in_network"] = df["in_network"].astype(object)
        df.loc[0, "member_region"] = None
        df.loc[1, "in_network"] = None
        return df

    out = str(tmp_path)
    with patch("src.transform.pd.read_sql", side_effect=with_blanks):
        run_transform(output_dir=out)
    assert "Unknown" in set(pd.read_csv(tmp_path / "monthly.csv")["member_region"])
    run_dw_load(str(tmp_path / "dw.duckdb"), report_dir=out, output_dir=out)  # totals match
