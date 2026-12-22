"""Logistic regression model for identifying high-cost insurance claimants."""

import argparse
import os

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .paths import safe_path
from .run_date import add_run_date_argument, age_on, resolve_run_date
from .utils import get_engine, logger

_CATEGORIES = ("member_region", "in_network")

_FEATURE_QUERY = """
    SELECT c.member_id, m.dob, m.region AS member_region, p.in_network,
           SUM(c.paid_amount) AS paid_total
    FROM insurance.claim c
    JOIN insurance.member m ON c.member_id = m.member_id
    JOIN insurance.provider p ON c.provider_id = p.provider_id
    GROUP BY c.member_id, m.dob, m.region, p.in_network
"""


def _build_features(
    df: pd.DataFrame, run_date: pd.Timestamp | str | None = None
) -> tuple[pd.DataFrame, pd.Series]:
    """Add age on the run date and the high-cost flag (top 10% of paid total); return (X, y).

    X holds only the features the source has. If it has ages, members without one are left out.
    """
    df["age"] = age_on(df["dob"], resolve_run_date(run_date))

    thresh = np.quantile(df["paid_total"], 0.9)
    df["high_cost"] = (df["paid_total"] > thresh).astype(int)

    features = [c for c in ("age", *_CATEGORIES) if df[c].notna().any()]
    if "age" in features and df["age"].isna().any():
        logger.warning("Model leaves out %d member(s) with no age", df["age"].isna().sum())
        df = df[df["age"].notna()]
    return df[features], df["high_cost"]


def _build_pipeline(features: list[str]) -> Pipeline:
    """Scale age, one-hot encode the categories, then fit a balanced logistic regression."""
    # Scale numeric features; encode categoricals; use class_weight for 90th-pctile imbalance
    pre = ColumnTransformer(
        [
            ("num", StandardScaler(), [c for c in features if c == "age"]),
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore"),
                [c for c in features if c in _CATEGORIES],
            ),
        ]
    )
    # memory=None: no caching of fitted steps. The model trains once per run, so a
    # cache folder would add files without saving any time.
    return Pipeline(
        [("pre", pre), ("clf", LogisticRegression(max_iter=1000, class_weight="balanced"))],
        memory=None,
    )


def _fit_and_score(model: Pipeline, X: pd.DataFrame, y: pd.Series) -> tuple[float, str]:
    """Fit *model* and return ``(score, metric_label)``.

    Uses a stratified 80/20 split when every class has at least two rows.
    Small seeded datasets in CI may not, so it falls back to training accuracy
    (or a 1.0 baseline when there is only one class).
    """
    class_counts = y.value_counts()
    can_stratify = y.nunique() > 1 and not class_counts.empty and class_counts.min() >= 2

    if can_stratify:
        x_train, x_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, stratify=y, random_state=42
        )
        model.fit(x_train, y_train)
        return model.score(x_test, y_test), "LogisticRegression accuracy"

    logger.warning(
        "Fallback model path used due to insufficient class counts for stratified split: %s",
        class_counts.to_dict(),
    )
    if y.nunique() < 2:
        return 1.0, "LogisticRegression skipped (single target class), baseline accuracy"
    model.fit(X, y)
    return model.score(X, y), "LogisticRegression train accuracy (fallback, no stratified split)"


def _write_metrics(output_dir: str, metric_label: str, score: float | None) -> None:
    """Write ``model_metrics.txt`` into *output_dir*."""
    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "model_metrics.txt"), "w", encoding="utf-8") as fh:
        fh.write(metric_label + ("" if score is None else f": {score:.4f}") + "\n")


def run_model(output_dir: str = "outputs", run_date: pd.Timestamp | str | None = None):
    """Train a logistic regression model to predict high-cost members and write metrics.

    Parameters
    ----------
    output_dir:
        Directory where ``model_metrics.txt`` is written.  Defaults to ``"outputs"``.
        Pass a client-specific path (e.g. ``"outputs/client_a"``) to isolate
        per-client results.
    run_date:
        Date the run is for; member age is worked out on this date.
        Defaults to ``$RUN_DATE``, else today (see ``src.run_date``).
    """
    df = pd.read_sql(_FEATURE_QUERY, get_engine(), parse_dates=["dob"])
    X, y = _build_features(df, run_date)
    if X.columns.empty:
        _write_metrics(output_dir, "Not trained, because the source has no member data", None)
        logger.warning("Model not trained: no age, region or network status in the source")
        return
    score, metric_label = _fit_and_score(_build_pipeline(list(X.columns)), X, y)
    _write_metrics(output_dir, metric_label, score)
    logger.info("Model accuracy: %.4f", score)


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point. Paths must stay inside the project folder."""
    ap = argparse.ArgumentParser(description="Run the high-cost member prediction model.")
    ap.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory to write model_metrics.txt (default: outputs).",
    )
    add_run_date_argument(ap)
    args = ap.parse_args(argv)
    run_model(output_dir=safe_path(args.output_dir), run_date=args.run_date)


if __name__ == "__main__":
    main()
