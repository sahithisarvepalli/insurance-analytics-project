"""Unit tests for src.model (no database needed)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
import pytest

from src.model import _build_features, _build_pipeline, _split_members, run_model

_FEATURES = ["age", "member_region", "in_network", "smoker"]


def _member_frame(n: int = 600) -> pd.DataFrame:
    """Return *n* members whose cost has nothing to do with their age, region, network or smoking."""
    return pd.DataFrame(
        {
            "member_id": range(n),
            "dob": pd.to_datetime(
                ["1960-01-01", "1980-06-15", "1995-03-30", "2005-12-01"] * (n // 4)
            ),
            "member_region": ["North", "South", "East", "West"] * (n // 4),
            "in_network": [True, False] * (n // 2),
            "smoker": [True, False, False, None] * (n // 4),
            "conditions": None,
            "paid_total": [float(i) for i in range(n)],
        }
    )


def _run(members: pd.DataFrame, folder) -> pd.DataFrame:
    with patch("src.model.get_engine"), patch("src.model.pd.read_sql", return_value=members):
        run_model(output_dir=str(folder))
    return pd.read_csv(folder / "model_metrics.csv", index_col="measure")


def test_build_features_flags_top_ten_percent():
    X, y = _build_features(_member_frame(40))
    assert list(X.columns) == _FEATURES
    assert y.sum() == 4  # paid_total 36..39 are above the 90th percentile
    assert (X["age"] >= 0).all()


def test_test_members_do_not_move_the_high_cost_cut_off():
    members = _member_frame()
    X, y = _build_features(members)
    paid = members.loc[X.index, "paid_total"]
    x_train, x_test, y_train, y_test = _split_members(X, y, paid)
    cut_off = paid.loc[x_train.index].quantile(0.9)
    assert (y_train == (paid.loc[x_train.index] > cut_off)).all()
    assert (y_test == (paid.loc[x_test.index] > cut_off)).all()
    assert len(x_test) == 120


def test_no_scores_when_the_training_cut_off_leaves_too_few_test_members(tmp_path):
    """55 members are high-cost overall, but the 11 held back fall under the training cut-off."""
    members = _member_frame(552)
    X, y = _build_features(members)
    _, x_test, _, _ = _split_members(X, y, members["paid_total"])
    high_cost = y[y == 1].index
    members.loc[high_cost.difference(x_test.index), "paid_total"] = 1_000_000.0
    metrics = _run(members, tmp_path)
    assert metrics.loc["Model"].tolist() == [
        "Not trained",
        "Fewer than 11 high-cost members to test on",
    ]


def test_each_condition_is_a_feature():
    """A member with none counts as 0 for every condition, not as unknown."""
    members = _member_frame(4)
    members["conditions"] = [["Diabetes", "Cancer"], None, ["Diabetes"], None]
    X, _ = _build_features(members)
    assert X.filter(like="condition: ").to_dict("list") == {
        "condition: Cancer": [1, 0, 0, 0],
        "condition: Diabetes": [1, 0, 1, 0],
    }


def test_conditions_that_drive_cost_make_the_model_useful(tmp_path):
    members = _member_frame()
    members["conditions"] = [["Kidney disease"] if i >= 540 else None for i in range(600)]
    assert _run(members, tmp_path).loc["AUC", "result"] == "1.00"


def test_pipeline_has_no_cache():
    assert _build_pipeline(_FEATURES).memory is None


def test_useful_model_scores_high_on_members_it_has_not_seen(tmp_path):
    members = _member_frame()
    members["member_region"] = ["Costly" if i >= 540 else "Other" for i in range(600)]
    with patch("src.model._MIN_CATEGORY", 10):
        metrics = _run(members, tmp_path)
    assert metrics["result"].to_dict() == {
        "AUC": "1.00",
        "High-cost members found": "100%",
        "Correct flags": "100%",
        "Members tested": "120",
    }
    assert metrics.loc["Correct flags", "meaning"].endswith("guessing gives 10%")


def test_useless_model_does_not_look_good(tmp_path):
    """Accuracy would reach 90% here by flagging nobody."""
    metrics = _run(_member_frame(), tmp_path)
    assert float(metrics.loc["AUC", "result"]) < 0.7
    assert int(metrics.loc["Correct flags", "result"].rstrip("%")) < 25


@pytest.mark.parametrize(("auc", "verdict"), [(0.55, True), (0.6, False)])
def test_a_model_close_to_guessing_says_so(auc, verdict, tmp_path):
    """Every report shows this row, so nobody reads the scores as a model to act on."""
    with patch("src.model.roc_auc_score", return_value=auc):
        metrics = _run(_member_frame(), tmp_path)
    assert ("Verdict" in metrics.index) is verdict
    if verdict:
        assert metrics.loc["Verdict", "result"] == "Close to guessing"


def test_model_that_flags_nobody_scores_zero(tmp_path):
    with patch("sklearn.pipeline.Pipeline.predict", return_value=[0] * 120):
        metrics = _run(_member_frame(), tmp_path)
    assert metrics.loc["High-cost members found", "result"] == "0%"
    assert metrics.loc["Correct flags", "result"] == "0%"


@pytest.mark.parametrize(("members", "trained"), [(540, False), (560, True)])
def test_too_few_high_cost_members_gives_no_scores(members, trained, tmp_path):
    metrics = _run(_member_frame(members), tmp_path)
    assert ("AUC" in metrics.index) is trained
    if not trained:
        assert metrics.loc["Model"].tolist() == ["Not trained", "Fewer than 55 high-cost members"]


def test_small_regions_share_one_group():
    X, y = _build_features(_member_frame())
    X = X.assign(member_region=["Big"] * 300 + [f"Small {i}" for i in range(300)])
    model = _build_pipeline(_FEATURES).fit(X, y)
    assert [n for n in model[0].get_feature_names_out() if "region" in n] == [
        "cat__member_region_Big",
        "cat__member_region_infrequent_sklearn",
    ]
