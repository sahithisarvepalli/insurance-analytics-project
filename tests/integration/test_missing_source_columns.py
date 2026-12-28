"""A column the source file lacks stays empty in every stage and is left out of the reports.

Runs both Kaggle layouts through their real config, from a small cached file.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pytest
from sqlalchemy import text

from src.build_pages import build_index_html, collect_stats
from src.dw_load import QualityCheckError, run_dw_load
from src.generate_html_report import generate_dashboard
from src.load import load_from_kaggle
from src.model import run_model
from src.report import main as write_workbook
from src.transform import run_transform
from src.utils import get_engine

_CONFIG = Path(__file__).resolve().parents[2] / "config" / "kaggle.yaml"
_NOT_IN_SOURCE = "billed_amount, allowed_amount, diagnosis_code, procedure_code, place_of_service"


def _charges() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "age": [20 + i for i in range(40)],
            "sex": ["male", "female"] * 20,
            "bmi": 25.0,
            "children": 0,
            "smoker": ["yes", "no"] * 20,
            "region": ["northwest"] * 20 + ["southeast"] * 20,
            "charges": [100.0 + i for i in range(40)],
        }
    )


def _admissions() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Name": "x",
            "Age": [20 + i for i in range(40)],
            "Gender": ["Male", "Female"] * 20,
            "Medical Condition": "Hypertension",
            "Date of Admission": ["2023-01-10"] * 20 + ["2023-02-10"] * 20,
            "Hospital": ["North"] * 20 + ["South"] * 20,
            "Billing Amount": [100.0 + i for i in range(40)],
        }
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("dataset", "source", "amount", "sheets", "left_out"),
    [
        (
            "insurance_charges/insurance.csv",
            _charges(),
            "charges",
            ["KPIs", "Model_Metrics"],
            "monthly, paid to billed, network, diagnosis, providers, conditions",
        ),
        (
            "healthcare_admissions/healthcare_dataset.csv",
            _admissions(),
            "billing amount",
            ["KPIs", "Monthly", "Model_Metrics"],
            "paid to billed, network, diagnosis, providers, conditions",
        ),
    ],
)
def test_missing_columns_are_not_reported(
    dataset, source, amount, sheets, left_out, empty_database, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "data" / "kaggle" / dataset
    path.parent.mkdir(parents=True)
    source.to_csv(path, index=False)
    out = str(tmp_path / "out")

    load_from_kaggle(str(_CONFIG), dataset.split("/", maxsplit=1)[0], "2026-01-01")
    run_transform(out, "2026-01-01")
    run_model(out, "2026-01-01")
    run_dw_load("dw.duckdb", report_dir=out, output_dir=out, run_date="2026-01-01")
    write_workbook("summary.xlsx", output_dir=out)
    dashboard = generate_dashboard(out, "Acme")
    hub = build_index_html([collect_stats(out, "client_a", "Acme")])

    with duckdb.connect("dw.duckdb", read_only=True) as dw:
        facts = dw.execute(f"SELECT {_NOT_IN_SOURCE} FROM fact_claims").df()
        providers = dw.execute("SELECT specialty, in_network, region FROM dim_provider").df()
    assert facts.isna().all().all()
    assert providers.isna().all().all()

    book = pd.read_excel("summary.xlsx", sheet_name=None)
    assert list(book) == sheets
    assert "in_network" not in book["KPIs"]
    assert book["KPIs"][f"Total {amount}"].sum() == source.iloc[:, -1].sum()

    assert f"the source file lacks the data: {left_out}." in dashboard
    for tab in left_out.replace(" ", "_").split(",_"):
        assert f'data-tab="{tab}"' not in dashboard
    assert "Out-of-Network" not in dashboard
    assert "In-Network" not in dashboard
    for page in (dashboard, hub):
        assert f"Total {amount}" in page
        assert "Total paid" not in page


@pytest.mark.integration
def test_a_few_missing_dates_still_stop_the_load(empty_database, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "data" / "kaggle" / "healthcare_admissions" / "healthcare_dataset.csv"
    path.parent.mkdir(parents=True)
    _admissions().to_csv(path, index=False)
    load_from_kaggle(str(_CONFIG), "healthcare_admissions", "2026-01-01")
    with get_engine().begin() as con:
        con.execute(text("UPDATE insurance.claim SET service_date = NULL WHERE member_id = 1"))
    out = str(tmp_path / "out")
    run_transform(out, "2026-01-01")
    with pytest.raises(QualityCheckError, match="date_key"):
        run_dw_load("dw.duckdb", report_dir=out, output_dir=out, run_date="2026-01-01")
