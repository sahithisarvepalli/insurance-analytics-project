"""Unit tests for src.pipeline_alert — the nightly failure issue body.

Tests verify that:
- Failed steps are read from the GitHub jobs API response.
- Failing warehouse checks are read from each failed client's dw_quality.json.
- The issue body names what failed, gives the fix steps, and says nothing was deployed.
"""

from __future__ import annotations

import json

from src.pipeline_alert import (
    build_issue_body,
    failed_steps,
    failing_checks,
    main,
    quality_failures,
)

_JOBS = {
    "jobs": [
        {
            "name": "client-analytics / Analytics — client_a",
            "conclusion": "failure",
            "steps": [
                {"name": "Run ETL transform", "conclusion": "success"},
                {"name": "Load DuckDB data warehouse", "conclusion": "failure"},
            ],
        },
        {"name": "client-analytics / Analytics — client_b", "conclusion": "success", "steps": []},
    ]
}


def test_failed_steps_lists_only_failures():
    assert failed_steps(_JOBS) == [
        ("client-analytics / Analytics — client_a", "Load DuckDB data warehouse")
    ]


def test_failed_job_without_failed_step():
    jobs = {"jobs": [{"name": "deploy", "conclusion": "failure", "steps": []}]}
    assert failed_steps(jobs) == [("deploy", "(no step reported)")]


def test_failing_checks_rules():
    checks = {"fact_claims_count": 0, "missing_member_refs": 3, "null_date_pk": 0}
    assert failing_checks(checks) == [("fact_claims_count", 0), ("missing_member_refs", 3)]


def test_quality_failures_reads_failed_artifacts(tmp_path):
    folder = tmp_path / "failed-client_a-run90"
    folder.mkdir()
    (folder / "dw_quality.json").write_text(
        json.dumps({"checks": {"fact_claims_dup_claim_id": 4, "fact_claims_count": 20}})
    )
    assert quality_failures(str(tmp_path)) == {"client_a": [("fact_claims_dup_claim_id", 4)]}
    assert quality_failures(str(tmp_path / "missing")) == {}


def test_issue_body_says_what_failed_and_what_to_do():
    body = build_issue_body(
        failed_steps(_JOBS),
        {"client_a": [("missing_member_refs", 3)]},
        "https://example.com/run/1",
        "90",
    )
    assert "[run #90](https://example.com/run/1)" in body
    assert "Nothing was deployed" in body
    assert "step **Load DuckDB data warehouse**" in body
    assert "`client_a` · `missing_member_refs` = 3" in body
    assert "Fix the source or the mapping" in body
    assert "closes itself" in body


def test_issue_body_unknown_step_gets_default_fix():
    body = build_issue_body([("job", "Mystery step")], {}, "u", "1")
    assert "find the first error" in body


def test_main_writes_body(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "jobs.json").write_text(json.dumps(_JOBS))
    main(["--jobs", "jobs.json", "--run-url", "u", "--run-number", "5", "--out", "alert.md"])
    assert "run #5" in (tmp_path / "alert.md").read_text()


def test_a_rejected_kaggle_file_points_at_the_column_map():
    """The nightly ingest now stops on a changed layout, not only on bad credentials."""
    body = build_issue_body(
        [("client-analytics / Analytics — client_c", "Ingest Kaggle dataset")], {}, "u", "9"
    )
    assert '"is not usable"' in body and "`column_map` in `config/kaggle.yaml`" in body
