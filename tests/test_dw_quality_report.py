"""Unit tests for saving failed DW quality checks (src.dw_load).

The failure alert reads dw_quality.json to name the failing checks, so a
failed run must still write it, marked as failed.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pandas as pd
import pytest

from src.dw_load import QualityCheckError, _cents, _evaluate_quality_results, _write_qa_report


def test_failed_checks_raise_with_counts():
    results = {
        "dim_member_count": 5,
        "dim_date_count": 3,
        "fact_claims_count": 9,
        "fact_claims_dup_claim_id": 2,
    }
    with pytest.raises(QualityCheckError) as exc:
        _evaluate_quality_results(results)
    assert exc.value.results is results
    assert exc.value.failures == ["duplicate claim_id in fact_claims"]
    assert isinstance(exc.value, RuntimeError)


def test_failed_report_is_written(tmp_path):
    _write_qa_report({"fact_claims_dup_claim_id": 2, "status": "failed"}, report_dir=str(tmp_path))
    saved = json.loads((tmp_path / "dw_quality.json").read_text())
    assert saved["checks"]["status"] == "failed"


def test_totals_compare_in_whole_cents():
    """Float noise from summing amounts is not a mismatch; one cent is."""
    assert _cents(0.1 + 0.2) == _cents(Decimal("0.30")) == 30
    assert _cents(Decimal("1234567.89")) == 123456789
    assert _cents(None) == 0


def test_report_records_the_run_date(tmp_path):
    _write_qa_report(
        {"status": "ok"}, report_dir=str(tmp_path), run_date=pd.Timestamp("2009-12-31")
    )
    payload = json.loads((tmp_path / "dw_quality.json").read_text(encoding="utf-8"))
    assert payload["run_date"] == "2009-12-31"
