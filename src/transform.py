"""Transform raw insurance claims data into KPI summaries and monthly aggregations."""

import argparse
import os

import pandas as pd
from sqlalchemy.engine import Engine

from .paths import safe_path
from .run_date import add_run_date_argument, age_band, age_on, resolve_run_date
from .source_data import export_amount_name
from .utils import get_engine, logger

_PAID_AMOUNT_COL = "paid_amount"
_BILLED_AMOUNT_COL = "billed_amount"
_ALLOWED_AMOUNT_COL = "allowed_amount"

# A member with three conditions counts under each, so these rows do not add up to all claims.
# Members with none share the row with an empty condition.
_CONDITION_QUERY = """
    SELECT mc.condition,
           COUNT(DISTINCT c.member_id) AS members,
           COUNT(*) AS claims,
           SUM(c.paid_amount) AS paid_total
    FROM insurance.claim c
    LEFT JOIN insurance.member_condition mc ON mc.member_id = c.member_id
    GROUP BY mc.condition
    ORDER BY paid_total DESC, mc.condition
"""


def _provider_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Return claims, members and costs of each provider, highest paid total first."""
    return (
        df.groupby(["provider_id", "source_id"], dropna=False)
        .agg(
            claims=("claim_id", "count"),
            members=("member_id", "nunique"),
            paid_total=(_PAID_AMOUNT_COL, "sum"),
            paid_avg=(_PAID_AMOUNT_COL, "mean"),
        )
        .reset_index()
        .sort_values(["paid_total", "provider_id"], ascending=[False, True])
    )


def _condition_summary(eng: Engine) -> pd.DataFrame:
    """Return members, claims and costs of each chronic condition."""
    df = pd.read_sql(_CONDITION_QUERY, eng)
    df["paid_per_member"] = (df["paid_total"] / df["members"]).round(2)
    return df


def run_transform(output_dir: str = "outputs", run_date: pd.Timestamp | str | None = None):
    """Run the full claims transformation pipeline and write CSV outputs.

    Parameters
    ----------
    output_dir:
        Directory where output CSV files are written.  Defaults to ``"outputs"``.
        Pass a client-specific path (e.g. ``"outputs/client_a"``) to isolate
        per-client reports.
    run_date:
        Date the run is for; ages and age bands are worked out on this date.
        Defaults to ``$RUN_DATE``, else today (see ``src.run_date``).
    """
    as_of = resolve_run_date(run_date)
    eng = get_engine()

    q = """
    SELECT
        c.claim_id,
        c.member_id,
        c.provider_id,
        c.service_date,
        c.billed_amount,
        c.allowed_amount,
        c.paid_amount,
        c.place_of_service,
        c.diagnosis_code,
        c.procedure_code,
        m.dob,
        m.region AS member_region,
        m.effective_date,
        p.in_network,
        p.source_id
    FROM insurance.claim c
    JOIN insurance.member m ON c.member_id = m.member_id
    JOIN insurance.provider p ON c.provider_id = p.provider_id
    """

    df = pd.read_sql(q, eng, parse_dates=["service_date", "dob", "effective_date"])
    logger.info("Loaded %d joined rows", len(df))

    # pandas reads a column with no values as objects; amounts must be numbers to be summed.
    df[_BILLED_AMOUNT_COL] = pd.to_numeric(df[_BILLED_AMOUNT_COL])
    df[_ALLOWED_AMOUNT_COL] = pd.to_numeric(df[_ALLOWED_AMOUNT_COL])

    # Label claims with no region, so they stay in every output.
    df["member_region"] = df["member_region"].fillna("Unknown")

    # Derivations
    df["age"] = age_on(df["dob"], as_of)
    df["age_band"] = age_band(df["age"])

    # KPIs — claim counts, paid totals, and averages by age band / region / network
    kpis = (
        df.groupby(["age_band", "member_region", "in_network"], dropna=False, observed=True)
        .agg(
            claims=("claim_id", "count"),
            paid_total=(_PAID_AMOUNT_COL, "sum"),
            paid_avg=(_PAID_AMOUNT_COL, "mean"),
        )
        .reset_index()
    )

    # Monthly summary — claim counts and paid totals by calendar month / region / network
    df["month"] = df["service_date"].dt.to_period("M").dt.to_timestamp()
    monthly = (
        df.groupby(["month", "member_region", "in_network"], dropna=False)
        .agg(claims=("claim_id", "count"), paid_total=(_PAID_AMOUNT_COL, "sum"))
        .reset_index()
    )

    # Paid-to-billed — paid vs billed vs allowed amounts by region / network
    # Paid-to-billed = paid_amount / billed_amount * 100 (where billed_amount > 0)
    # min_count=1 keeps a total empty, not 0, when the source has no such amount.
    by_network = df.groupby(["member_region", "in_network"], dropna=False)
    paid_to_billed = (
        by_network.agg(claims=("claim_id", "count"))
        .assign(
            billed_total=by_network[_BILLED_AMOUNT_COL].sum(min_count=1),
            allowed_total=by_network[_ALLOWED_AMOUNT_COL].sum(min_count=1),
            paid_total=by_network[_PAID_AMOUNT_COL].sum(),
        )
        .reset_index()
    )
    billed_positive = paid_to_billed["billed_total"] > 0
    paid_to_billed["paid_to_billed_pct"] = (
        (paid_to_billed["paid_total"] / paid_to_billed["billed_total"].where(billed_positive) * 100)
        .where(billed_positive)
        .round(2)
    )
    paid_to_billed["allowed_ratio_pct"] = (
        (
            paid_to_billed["allowed_total"]
            / paid_to_billed["billed_total"].where(billed_positive)
            * 100
        )
        .where(billed_positive)
        .round(2)
    )

    # Network utilization — in-network vs out-of-network claim and cost summary
    network_summary = (
        df.groupby("in_network", dropna=False)
        .agg(
            claims=("claim_id", "count"),
            paid_total=(_PAID_AMOUNT_COL, "sum"),
            paid_avg=(_PAID_AMOUNT_COL, "mean"),
        )
        .reset_index()
    )
    network_summary["utilization_pct"] = (network_summary["claims"] / len(df) * 100).round(2)

    # Diagnosis summary — claims and costs by ICD diagnosis code
    by_diagnosis = df.groupby("diagnosis_code", dropna=False)
    diagnosis_summary = (
        by_diagnosis.agg(
            claims=("claim_id", "count"),
            paid_total=(_PAID_AMOUNT_COL, "sum"),
            paid_avg=(_PAID_AMOUNT_COL, "mean"),
        )
        .assign(billed_total=by_diagnosis[_BILLED_AMOUNT_COL].sum(min_count=1))
        .reset_index()
        .sort_values("paid_total", ascending=False)
    )

    # Persist
    os.makedirs(output_dir, exist_ok=True)
    kpis.to_csv(os.path.join(output_dir, "kpis.csv"), index=False)
    monthly.to_csv(os.path.join(output_dir, "monthly.csv"), index=False)
    paid_to_billed.to_csv(os.path.join(output_dir, "paid_to_billed.csv"), index=False)
    network_summary.to_csv(os.path.join(output_dir, "network_summary.csv"), index=False)
    diagnosis_summary.to_csv(os.path.join(output_dir, "diagnosis_summary.csv"), index=False)
    _provider_summary(df).to_csv(os.path.join(output_dir, "provider_summary.csv"), index=False)
    _condition_summary(eng).to_csv(os.path.join(output_dir, "condition_summary.csv"), index=False)
    export_amount_name(eng, output_dir)
    logger.info(
        "Wrote %s/{kpis,monthly,paid_to_billed,network_summary,diagnosis_summary,"
        "provider_summary,condition_summary}.csv",
        output_dir,
    )


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point. Paths must stay inside the project folder."""
    ap = argparse.ArgumentParser(description="Run the insurance claims transformation pipeline.")
    ap.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory to write output CSV files (default: outputs).",
    )
    add_run_date_argument(ap)
    args = ap.parse_args(argv)
    run_transform(output_dir=safe_path(args.output_dir), run_date=args.run_date)


if __name__ == "__main__":
    main()
