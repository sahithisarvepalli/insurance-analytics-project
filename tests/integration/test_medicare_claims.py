"""The Medicare layout through its real Kaggle config: split claims, coded members, conditions."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pytest
from sqlalchemy import text

from src.dw_load import run_dw_load
from src.generate_html_report import generate_dashboard
from src.load import load_from_kaggle
from src.model import _FEATURE_QUERY
from src.source_data import read_amount_name
from src.transform import run_transform
from src.utils import get_engine

_CONFIG = Path(__file__).resolve().parents[2] / "config" / "kaggle.yaml"
_AS_OF = "2009-12-31"
_CONDITIONS = (
    "Alzheimer Heartfailure KidneyDisease Cancer ObstrPulmonary Depression Diabetes "
    "IschemicHeart Osteoporasis rheumatoidarthritis stroke"
).split()


def _member(bene: str, state: int, has: tuple[str, ...] = (), renal: str = "0") -> dict:
    flags = {f"ChronicCond_{name}": 1 if name in has else 2 for name in _CONDITIONS}
    return {
        "BeneID": bene,
        "DOB": "1939-12-01",
        "Gender": 2,
        "State": state,
        "RenalDiseaseIndicator": renal,
        **flags,
    }


def _claim(claim: str, bene: str, provider: str, code: str | None, amount: int) -> dict:
    return {
        "ClaimID": claim,
        "BeneID": bene,
        "Provider": provider,
        "ClaimStartDt": "2009-03-01",
        "ClmDiagnosisCode_1": code,
        "ClmProcedureCode_1": 66,
        "InscClaimAmtReimbursed": amount,
    }


def _write_source(folder: Path) -> None:
    folder.mkdir(parents=True)
    members = [
        _member("B1", 5, ("Diabetes", "Cancer")),
        _member("B2", 54, ("Diabetes",), renal="Y"),
        _member("B3", 10),
    ]
    files = {
        "Train_Beneficiarydata": members,
        "Train_Inpatientdata": [_claim("CLM1", "B1", "P1", "0389", 7000)],
        "Train_Outpatientdata": [
            _claim("CLM2", "B1", "P2", "4019", 100),
            _claim("CLM3", "B2", "P1", None, 60),
            _claim("CLM4", "B3", "P2", "V5883", 40),
        ],
    }
    for name, rows in files.items():
        pd.DataFrame(rows).to_csv(folder / f"{name}-1542865627584.csv", index=False)


@pytest.mark.integration
def test_medicare_claims_reach_every_stage(empty_database, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_source(tmp_path / "data" / "kaggle" / "medicare_synthetic")
    out = str(tmp_path / "out")

    load_from_kaggle(str(_CONFIG), "medicare_synthetic", _AS_OF)
    run_transform(out, _AS_OF)
    run_dw_load("dw.duckdb", report_dir=out, output_dir=out, run_date=_AS_OF)

    with get_engine().connect() as con:
        inpatient = con.execute(
            text(
                "SELECT c.source_claim_id, m.person_id, m.gender, m.region, c.diagnosis_code,"
                " c.procedure_code,"
                " c.paid_amount::float FROM insurance.claim c JOIN insurance.member m"
                " USING (member_id) WHERE place_of_service = 'Inpatient'"
            )
        ).all()
    # The diagnosis keeps its leading zero. The procedure code is ambiguous, so it is not loaded.
    assert [tuple(r) for r in inpatient] == [("CLM1", "B1", "Female", "CA", "0389", None, 7000.0)]
    assert read_amount_name(out) == "reimbursed amount"
    assert set(pd.read_csv(f"{out}/kpis.csv")["age_band"]) == {"61+"}

    providers = pd.read_csv(f"{out}/provider_summary.csv").set_index("source_id")
    assert providers[["claims", "members", "paid_total"]].to_dict("index") == {
        "P1": {"claims": 2, "members": 2, "paid_total": 7060.0},
        "P2": {"claims": 2, "members": 2, "paid_total": 140.0},
    }

    # B1 counts under both conditions. B3 has none and stays, in the row with no condition.
    conditions = pd.read_csv(f"{out}/condition_summary.csv")
    conditions["condition"] = conditions["condition"].fillna("none")
    assert conditions.set_index("condition")["paid_per_member"].to_dict() == {
        "Diabetes": 3580.0,
        "Cancer": 7100.0,
        "End-stage renal disease": 60.0,
        "none": 40.0,
    }
    # One row per member: two conditions must not double the paid total.
    members = pd.read_sql(_FEATURE_QUERY, get_engine())
    assert members["paid_total"].tolist() == [7100.0, 60.0, 40.0]
    assert [sorted(c or []) for c in members["conditions"]] == [
        ["Cancer", "Diabetes"],
        ["Diabetes", "End-stage renal disease"],
        [],
    ]
    with duckdb.connect("dw.duckdb", read_only=True) as dw:
        assert dw.execute("SELECT COUNT(*) FROM summary_condition").fetchone() == (4,)
        assert dw.execute("SELECT SUM(paid_total) FROM summary_provider").fetchone() == (7200.0,)

    # Every group here is under 11 claims, so the page shows no provider.
    dashboard = generate_dashboard(out, "Medicare", data_note="Synthetic <data>")
    assert "Synthetic &lt;data&gt;" in dashboard
    assert '"P1"' not in dashboard
    assert "network" in dashboard.split("lacks the data:")[1].split("</p>")[0]
