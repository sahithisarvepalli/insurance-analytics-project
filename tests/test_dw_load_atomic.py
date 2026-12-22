"""A DW reload that fails part-way leaves the previous load in place (backlog task #1).

No Postgres needed: the loaders are replaced with small fakes that write to the
real DuckDB file, so the test exercises DuckDB's own transaction and rollback.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import duckdb
import pytest

from src import dw_load
from src.dw_load import QualityCheckError, run_dw_load

_OLD_MEMBER = (1, "old")
_NEW_MEMBER = (2, "new")


def _seed_previous_load(path: str) -> None:
    dw = dw_load.get_dw_conn(path)
    dw.execute("INSERT INTO dim_member (member_id, region) VALUES (?, ?)", list(_OLD_MEMBER))
    dw.execute("CREATE TABLE summary_kpis AS SELECT 'old' AS marker")
    dw.close()


def _replace_members(dw, engine, as_of) -> None:
    """Fake load_dim_member: does the same DELETE + INSERT the real one does."""
    dw.execute("DELETE FROM dim_member")
    dw.execute("INSERT INTO dim_member (member_id, region) VALUES (?, ?)", list(_NEW_MEMBER))


def _members(path: str) -> list[tuple]:
    conn = duckdb.connect(path, read_only=True)
    try:
        return conn.execute("SELECT member_id, region FROM dim_member").fetchall()
    finally:
        conn.close()


def _run(path: str, tmp_path, **patches):
    targets = {
        "load_dim_member": _replace_members,
        "load_dim_provider": MagicMock(),
        "load_dim_date": MagicMock(),
        "load_fact_claims": MagicMock(),
        "load_summaries": MagicMock(),
        "unmatched_totals": MagicMock(return_value=[]),
        **patches,
    }
    with patch("src.dw_load.get_engine", return_value=MagicMock()):
        with patch.multiple("src.dw_load", **targets):
            run_dw_load(path, report_dir=str(tmp_path / "reports"), run_date="2026-12-08")


def test_failure_after_dim_member_keeps_previous_load(tmp_path):
    path = str(tmp_path / "dw.duckdb")
    _seed_previous_load(path)

    boom = MagicMock(side_effect=RuntimeError("provider read failed"))
    with pytest.raises(RuntimeError, match="provider read failed"):
        _run(path, tmp_path, load_dim_provider=boom)

    assert _members(path) == [_OLD_MEMBER]


def test_failed_summary_replace_keeps_previous_summary(tmp_path):
    path = str(tmp_path / "dw.duckdb")
    _seed_previous_load(path)

    def replace_then_fail(dw, output_dir="outputs"):
        dw.execute("CREATE OR REPLACE TABLE summary_kpis AS SELECT 'new' AS marker")
        raise FileNotFoundError("monthly.csv")

    with pytest.raises(FileNotFoundError):
        _run(path, tmp_path, load_summaries=replace_then_fail)

    conn = duckdb.connect(path, read_only=True)
    try:
        assert conn.execute("SELECT marker FROM summary_kpis").fetchall() == [("old",)]
    finally:
        conn.close()
    assert _members(path) == [_OLD_MEMBER]


def test_failed_quality_check_rolls_back_and_reports(tmp_path):
    path = str(tmp_path / "dw.duckdb")
    _seed_previous_load(path)

    failing = MagicMock(side_effect=QualityCheckError({"fact_claims_count": 0}, ["empty"]))
    with pytest.raises(QualityCheckError):
        _run(path, tmp_path, run_quality_checks=failing)

    assert _members(path) == [_OLD_MEMBER]
    report = json.loads((tmp_path / "reports" / "dw_quality.json").read_text())
    assert report["checks"]["status"] == "failed"


def test_unmatched_totals_roll_back_and_are_reported(tmp_path):
    path = str(tmp_path / "dw.duckdb")
    _seed_previous_load(path)

    with pytest.raises(QualityCheckError, match="monthly.csv has 40"):
        _run(
            path,
            tmp_path,
            run_quality_checks=MagicMock(return_value={"status": "ok"}),
            unmatched_totals=MagicMock(return_value=["monthly.csv has 40 claims"]),
        )

    assert _members(path) == [_OLD_MEMBER]
    checks = json.loads((tmp_path / "reports" / "dw_quality.json").read_text())["checks"]
    assert (checks["status"], checks["unmatched_totals"]) == ("failed", 1)


def test_successful_load_commits(tmp_path):
    path = str(tmp_path / "dw.duckdb")
    _seed_previous_load(path)

    passing = MagicMock(return_value={"status": "ok"})
    _run(path, tmp_path, run_quality_checks=passing)

    assert _members(path) == [_NEW_MEMBER]
