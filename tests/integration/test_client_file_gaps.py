"""Client files with gaps still load, and a failed load leaves the previous data alone."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from src.dw_load import run_dw_load
from src.generate_html_report import generate_dashboard
from src.load import load_from_client_csv
from src.model import run_model
from src.transform import run_transform
from src.utils import get_engine

_RUN_DATE = "2026-01-01"


def _claims(**changes) -> pd.DataFrame:
    """Return 40 claims with text IDs and only the required columns, plus *changes*."""
    columns = {
        "member_id": [f"P{i:02d}" for i in range(20)] * 2,
        "provider_id": "D1",
        "service_date": "2025-03-01",
        "diagnosis_code": "I10",
        "procedure_code": "99213",
        "paid_amount": [100.0 + i for i in range(40)],
    }
    return pd.DataFrame({**columns, **changes})


def _load(folder: Path, claims: pd.DataFrame, run_date: str = _RUN_DATE) -> None:
    claims.to_csv(folder / "claims.csv", index=False)
    config = folder / "acme.yaml"
    config.write_text(
        yaml.safe_dump({"client_id": "acme", "files": {"claims": str(folder / "claims.csv")}})
    )
    load_from_client_csv(str(config), run_date)


def _query(sql: str) -> list:
    with get_engine().connect() as con:
        return con.execute(text(sql)).fetchall()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("extra", "model"),
    [
        ({}, "Not trained, because the source has no member data"),
        ({"region": ["North", "South"] * 20}, "LogisticRegression accuracy"),
        ({"age": [None, 0, 30, 45] * 10}, "LogisticRegression"),
    ],
    ids=["no member data", "no age", "some ages missing"],
)
def test_required_columns_and_text_ids_are_enough(extra, model, empty_database, tmp_path):
    paid = [-50.0, *range(100, 139)]  # a reversal
    dates = ["1998-06-01", *["2025-03-01"] * 39]
    _load(tmp_path, _claims(paid_amount=paid, service_date=dates, **extra))

    out = str(tmp_path / "out")
    run_transform(out, _RUN_DATE)
    run_model(out, _RUN_DATE)
    run_dw_load(str(tmp_path / "dw.duckdb"), report_dir=out, output_dir=out, run_date=_RUN_DATE)

    assert _query("SELECT COUNT(*), SUM(paid_amount)::float FROM insurance.claim") == [
        (40, float(sum(paid)))
    ]
    assert _query("SELECT person_id FROM insurance.member ORDER BY 1 LIMIT 1") == [("P00",)]
    assert (tmp_path / "out" / "model_metrics.txt").read_text().startswith(model)
    assert model in generate_dashboard(out, "Acme")


@pytest.mark.integration
def test_unknown_age_is_not_a_newborn(empty_database, tmp_path):
    _load(tmp_path, _claims(age=[None, 0, 30, 45] * 10))
    run_transform(str(tmp_path), _RUN_DATE)
    kpis = pd.read_csv(tmp_path / "kpis.csv").groupby("age_band", dropna=False)["claims"].sum()
    assert kpis["0-18"] == 10
    assert kpis[kpis.index.isna()].tolist() == [10]


@pytest.mark.integration
def test_run_date_sets_the_birth_dates(empty_database, tmp_path):
    _load(tmp_path, _claims(age=0), run_date="2025-06-30")
    assert _query("SELECT DISTINCT dob::text FROM insurance.member") == [("2025-06-30",)]


@pytest.mark.integration
def test_failed_load_keeps_the_previous_data(empty_database, tmp_path):
    _load(tmp_path, _claims())
    too_large = _claims(paid_amount=1e12)  # over NUMERIC(12,2), so the last insert fails
    with pytest.raises(DBAPIError):
        _load(tmp_path, too_large)
    assert _query("SELECT COUNT(*) FROM insurance.claim") == [(40,)]
