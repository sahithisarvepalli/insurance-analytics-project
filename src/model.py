"""Logistic regression model for identifying high-cost insurance claimants."""

import argparse
import os

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .paths import safe_path
from .run_date import add_run_date_argument, age_on, resolve_run_date
from .utils import get_engine, logger

_CATEGORIES = ("member_region", "in_network", "smoker")
_CONDITION_PREFIX = "condition: "

# One row per member, in a fixed order so that a rerun holds back the same members.
# In network means every claim was. Conditions are NULL for a member with none.
_FEATURE_QUERY = """
    SELECT c.member_id, m.dob, m.region AS member_region, m.smoker,
           BOOL_AND(p.in_network) AS in_network,
           (SELECT ARRAY_AGG(mc.condition) FROM insurance.member_condition mc
            WHERE mc.member_id = c.member_id) AS conditions,
           SUM(c.paid_amount) AS paid_total
    FROM insurance.claim c
    JOIN insurance.member m ON c.member_id = m.member_id
    JOIN insurance.provider p ON c.provider_id = p.provider_id
    GROUP BY c.member_id, m.dob, m.region, m.smoker
    ORDER BY c.member_id
"""

_TEST_SHARE = 0.2
# 20% of 55 is 11: scores of a smaller group could describe a person (see src/privacy.py).
_MIN_HIGH_COST = 55
# A region or other category with fewer training members than this joins one shared group.
_MIN_CATEGORY = 100
# Below this AUC the ranking is too close to guessing to pick members with.
_USEFUL_AUC = 0.6


def _condition_flags(conditions: pd.Series) -> pd.DataFrame:
    """Return one 1/0 column per chronic condition, or no columns if the source has none."""
    flags = pd.get_dummies(conditions.explode(), dtype=int).groupby(level=0).max()
    return flags.add_prefix(_CONDITION_PREFIX)


def _build_features(
    df: pd.DataFrame, run_date: pd.Timestamp | str | None = None
) -> tuple[pd.DataFrame, pd.Series]:
    """Add age on the run date and the high-cost flag (top 10% of paid total); return (X, y).

    X holds only the features the source has. If it has ages, members without one are left out.
    This flag sizes the split and the minimum count; the model's own labels use the training
    members' cut-off (``_split_members``).
    """
    df["age"] = age_on(df["dob"], resolve_run_date(run_date))

    thresh = np.quantile(df["paid_total"], 0.9)
    df["high_cost"] = (df["paid_total"] > thresh).astype(int)

    flags = _condition_flags(df["conditions"])
    df = df.join(flags)
    features = [c for c in ("age", *_CATEGORIES) if df[c].notna().any()] + list(flags.columns)
    if "age" in features and df["age"].isna().any():
        logger.warning("Model leaves out %d member(s) with no age", df["age"].isna().sum())
        df = df[df["age"].notna()]
    return df[features], df["high_cost"]


def _build_pipeline(features: list[str]) -> Pipeline:
    """Scale age, one-hot encode the categories, then fit a balanced logistic regression.

    Condition flags are 1 or 0 already, so they pass through.
    """
    # Scale numeric features; encode categoricals; use class_weight for 90th-pctile imbalance
    pre = ColumnTransformer(
        [
            ("num", StandardScaler(), [c for c in features if c == "age"]),
            (
                "cat",
                OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=_MIN_CATEGORY),
                [c for c in features if c in _CATEGORIES],
            ),
            (
                "flag",
                "passthrough",
                [c for c in features if c.startswith(_CONDITION_PREFIX)],
            ),
        ]
    )
    # memory=None: no caching of fitted steps. The model trains once per run, so a
    # cache folder would add files without saving any time.
    return Pipeline(
        [("pre", pre), ("clf", LogisticRegression(max_iter=1000, class_weight="balanced"))],
        memory=None,
    )


def _split_members(
    X: pd.DataFrame, y: pd.Series, paid: pd.Series
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Hold back 20% of members and label both parts with the training members' 90th percentile.

    The split is stratified on *y*, the label over all members, only so both parts get
    their share of high-cost members. The cut-off itself comes from training members, so
    the test members play no part in what counts as high-cost.
    """
    x_train, x_test = train_test_split(X, test_size=_TEST_SHARE, stratify=y, random_state=42)
    thresh = np.quantile(paid.loc[x_train.index], 0.9)
    y_train = (paid.loc[x_train.index] > thresh).astype(int)
    y_test = (paid.loc[x_test.index] > thresh).astype(int)
    return x_train, x_test, y_train, y_test


def _measure(
    model: Pipeline, X: pd.DataFrame, y: pd.Series, paid: pd.Series
) -> list[tuple[str, str, str]]:
    """Train on 80% of members and return ``(measure, result, meaning)`` rows for the rest.

    Accuracy is left out: calling nobody high-cost is already 90% accurate.
    """
    x_train, x_test, y_train, y_test = _split_members(X, y, paid)
    # The training cut-off can be above the one that sized the split, so count again.
    fewest = round(_MIN_HIGH_COST * _TEST_SHARE)
    if y_test.sum() < fewest:
        problem = f"Fewer than {fewest} high-cost members to test on"
        logger.warning("Model not trained: %s", problem)
        return [("Model", "Not trained", problem)]
    model.fit(x_train, y_train)
    flagged = model.predict(x_test)
    auc = roc_auc_score(y_test, model.predict_proba(x_test)[:, 1])
    found = recall_score(y_test, flagged)
    correct = precision_score(y_test, flagged, zero_division=0)
    rows = [
        ("AUC", f"{auc:.2f}", "0.5 is guessing and 1 is perfect"),
        ("High-cost members found", f"{found:.0%}", "Share of high-cost members the model flags"),
        (
            "Correct flags",
            f"{correct:.0%}",
            f"Share of flagged members who are high-cost; guessing gives {y_test.mean():.0%}",
        ),
        ("Members tested", f"{len(y_test):,}", "Held back from training"),
    ]
    if auc < _USEFUL_AUC:
        rows.append(
            (
                "Verdict",
                "Close to guessing",
                f"An AUC under {_USEFUL_AUC} is too close to guessing to pick members with",
            )
        )
    return rows


def _not_trained(X: pd.DataFrame, y: pd.Series) -> str | None:
    """Return why no model can be trained, or None if one can."""
    if X.columns.empty:
        return "The source has no member data"
    if y.sum() < _MIN_HIGH_COST:
        return f"Fewer than {_MIN_HIGH_COST} high-cost members"
    return None


def run_model(output_dir: str = "outputs", run_date: pd.Timestamp | str | None = None):
    """Train a logistic regression model to predict high-cost members and write its measures.

    Parameters
    ----------
    output_dir:
        Directory where ``model_metrics.csv`` is written.  Defaults to ``"outputs"``.
        Pass a client-specific path (e.g. ``"outputs/client_a"``) to isolate
        per-client results.
    run_date:
        Date the run is for; member age is worked out on this date.
        Defaults to ``$RUN_DATE``, else today (see ``src.run_date``).
    """
    df = pd.read_sql(_FEATURE_QUERY, get_engine(), parse_dates=["dob"])
    X, y = _build_features(df, run_date)
    problem = _not_trained(X, y)
    if problem:
        logger.warning("Model not trained: %s", problem)
        rows = [("Model", "Not trained", problem)]
    else:
        paid = df.loc[X.index, "paid_total"]
        rows = _measure(_build_pipeline(list(X.columns)), X, y, paid)
        logger.info("Model on %s: %s", list(X.columns), {name: value for name, value, _ in rows})
    os.makedirs(output_dir, exist_ok=True)
    pd.DataFrame(rows, columns=["measure", "result", "meaning"]).to_csv(
        os.path.join(output_dir, "model_metrics.csv"), index=False
    )


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point. Paths must stay inside the project folder."""
    ap = argparse.ArgumentParser(description="Run the high-cost member prediction model.")
    ap.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory to write model_metrics.csv (default: outputs).",
    )
    add_run_date_argument(ap)
    args = ap.parse_args(argv)
    run_model(output_dir=safe_path(args.output_dir), run_date=args.run_date)


if __name__ == "__main__":
    main()
