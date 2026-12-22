"""Unit tests for the helpers in src.model (no database needed)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from src.model import (
    _build_features,
    _build_pipeline,
    _fit_and_score,
    _write_metrics,
    run_model,
)


def _member_frame(n: int = 40) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "member_id": range(n),
            "dob": pd.to_datetime(
                ["1960-01-01", "1980-06-15", "1995-03-30", "2005-12-01"] * (n // 4)
            ),
            "member_region": ["North", "South", "East", "West"] * (n // 4),
            "in_network": [True, False] * (n // 2),
            "paid_total": [float(i) for i in range(n)],
        }
    )


def test_build_features_flags_top_ten_percent():
    X, y = _build_features(_member_frame(40))
    assert list(X.columns) == ["age", "member_region", "in_network"]
    assert y.sum() == 4  # paid_total 36..39 are above the 90th percentile
    assert (X["age"] >= 0).all()


def test_pipeline_has_no_cache():
    assert _build_pipeline(["age", "member_region", "in_network"]).memory is None


def test_fit_and_score_uses_stratified_split_when_possible():
    X, y = _build_features(_member_frame(40))
    score, label = _fit_and_score(_build_pipeline(["age", "member_region", "in_network"]), X, y)
    assert label == "LogisticRegression accuracy"
    assert 0.0 <= score <= 1.0


def test_fit_and_score_single_class_returns_baseline():
    X, _ = _build_features(_member_frame(8))
    y = pd.Series([0] * len(X))
    score, label = _fit_and_score(_build_pipeline(["age", "member_region", "in_network"]), X, y)
    assert score == 1.0
    assert label.startswith("LogisticRegression skipped")


def test_fit_and_score_falls_back_to_train_accuracy_with_one_rare_row():
    X, _ = _build_features(_member_frame(8))
    y = pd.Series([0] * (len(X) - 1) + [1])
    score, label = _fit_and_score(_build_pipeline(["age", "member_region", "in_network"]), X, y)
    assert label == "LogisticRegression train accuracy (fallback, no stratified split)"
    assert 0.0 <= score <= 1.0


def test_write_metrics_format(tmp_path):
    _write_metrics(str(tmp_path / "out"), "LogisticRegression accuracy", 0.123456)
    text = (tmp_path / "out" / "model_metrics.txt").read_text(encoding="utf-8")
    assert text == "LogisticRegression accuracy: 0.1235\n"


def test_run_model_writes_metrics_file(tmp_path):
    with (
        patch("src.model.get_engine"),
        patch("src.model.pd.read_sql", return_value=_member_frame()),
    ):
        run_model(output_dir=str(tmp_path))
    text = (tmp_path / "model_metrics.txt").read_text(encoding="utf-8")
    assert text.startswith("LogisticRegression accuracy: ")
