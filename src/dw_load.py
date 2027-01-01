"""Load the insurance analytics data warehouse into a DuckDB columnar database.

The DW file (outputs/insurance_dw.duckdb) is rebuilt on every pipeline run:
  1. Dimensions  – dim_member, dim_provider, dim_date
  2. Fact table  – fact_claims
  3. Summaries   – summary_kpis, summary_monthly, summary_paid_to_billed, summary_network,
                   summary_provider, summary_condition

The rebuild is one transaction that commits only after the quality checks pass,
so a failed run leaves the previous load untouched for readers and reports.

Summary tables are created dynamically from the CSV outputs produced by src.transform,
so they always reflect the latest aggregation logic without a rigid schema constraint.
"""

import argparse
import json
import os
from datetime import UTC, datetime
from importlib import resources

import duckdb
import pandas as pd
from sqlalchemy.engine import Engine

from .paths import safe_path
from .run_date import (
    FIRST_DATE,
    add_run_date_argument,
    age_band,
    age_on,
    last_date,
    resolve_run_date,
)
from .utils import get_engine, logger

_DEFAULT_DW_PATH = "outputs/insurance_dw.duckdb"
_DEFAULT_REPORT_DIR = "build/reports"

# Each of these splits the same claims, so each must add up to the same totals.
# condition_summary.csv is not here: a member with two conditions counts in both.
_TRANSFORM_FILES = (
    "kpis.csv",
    "monthly.csv",
    "paid_to_billed.csv",
    "network_summary.csv",
    "diagnosis_summary.csv",
    "provider_summary.csv",
)


def _read_ddl() -> str:
    """Return the DW DDL SQL bundled with the package."""
    ref = resources.files("src.sql").joinpath("ddl_dw.sql")
    return ref.read_text(encoding="utf-8")


def get_dw_conn(path: str = _DEFAULT_DW_PATH) -> duckdb.DuckDBPyConnection:
    """Open (or create) a DuckDB file at *path* and apply the DW schema DDL."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = duckdb.connect(path)
    ddl = _read_ddl()
    for stmt in ddl.split(";"):
        # Skip fragments that contain no real SQL (blank lines or comments only)
        meaningful = "\n".join(
            line for line in stmt.splitlines() if line.strip() and not line.strip().startswith("--")
        ).strip()
        if meaningful:
            conn.execute(meaningful)
    return conn


def load_dim_member(
    dw: duckdb.DuckDBPyConnection, engine: Engine, run_date: pd.Timestamp | str | None = None
) -> None:
    """Load dim_member from Postgres insurance.member, deriving age_band on the run date."""
    df = pd.read_sql(
        "SELECT member_id, person_id, dob, gender, region FROM insurance.member",
        engine,
        parse_dates=["dob"],
    )
    df["age"] = age_on(df["dob"], resolve_run_date(run_date))
    df["age_band"] = age_band(df["age"]).astype(object)
    df = df.drop(columns=["age"])
    dw.execute("DELETE FROM dim_member")  # noqa: S608
    dw.register("_dim_member", df)
    dw.execute(
        "INSERT INTO dim_member (member_id, person_id, dob, gender, region, age_band) "
        "SELECT member_id, person_id, dob, gender, region, age_band FROM _dim_member"
    )
    dw.unregister("_dim_member")
    logger.info("dim_member: loaded %d rows", len(df))


def load_dim_provider(dw: duckdb.DuckDBPyConnection, engine: Engine) -> None:
    """Load dim_provider from Postgres insurance.provider."""
    df = pd.read_sql(
        "SELECT provider_id, source_id, specialty, in_network, region FROM insurance.provider",
        engine,
    )
    dw.execute("DELETE FROM dim_provider")  # noqa: S608
    dw.register("_dim_provider", df)
    dw.execute(
        "INSERT INTO dim_provider (provider_id, source_id, specialty, in_network, region) "
        "SELECT provider_id, source_id, specialty, in_network, region FROM _dim_provider"
    )
    dw.unregister("_dim_provider")
    logger.info("dim_provider: loaded %d rows", len(df))


def load_dim_date(
    dw: duckdb.DuckDBPyConnection, run_date: pd.Timestamp | str | None = None
) -> None:
    """Generate and load a date dimension from ``FIRST_DATE`` to one year after the run date."""
    end = last_date(resolve_run_date(run_date))
    df = pd.DataFrame({"date_key": pd.date_range(start=FIRST_DATE, end=end, freq="D")})
    df["year"] = df["date_key"].dt.year
    df["month_num"] = df["date_key"].dt.month
    df["month_name"] = df["date_key"].dt.strftime("%B")
    df["quarter"] = df["date_key"].dt.quarter
    df["day_of_week"] = df["date_key"].dt.strftime("%A")
    dw.execute("DELETE FROM dim_date")  # noqa: S608
    dw.register("_dim_date", df)
    dw.execute(
        "INSERT INTO dim_date "
        "SELECT date_key, year, month_num, month_name, quarter, day_of_week FROM _dim_date"
    )
    dw.unregister("_dim_date")
    logger.info("dim_date: loaded %d rows", len(df))


def load_fact_claims(dw: duckdb.DuckDBPyConnection, engine: Engine) -> None:
    """Load fact_claims from Postgres insurance.claim, mapping service_date to date_key."""
    df = pd.read_sql(
        """
        SELECT claim_id, source_claim_id, member_id, provider_id, service_date,
               billed_amount, allowed_amount, paid_amount,
               diagnosis_code, procedure_code, place_of_service
        FROM insurance.claim
        """,
        engine,
        parse_dates=["service_date"],
    )
    df = df.rename(columns={"service_date": "date_key"})
    dw.execute("DELETE FROM fact_claims")  # noqa: S608
    dw.register("_fact_claims", df)
    dw.execute(
        "INSERT INTO fact_claims (claim_id, source_claim_id, member_id, provider_id, date_key, "
        "billed_amount, allowed_amount, paid_amount, diagnosis_code, procedure_code, "
        "place_of_service) "
        "SELECT claim_id, source_claim_id, member_id, provider_id, date_key, "
        "billed_amount, allowed_amount, paid_amount, "
        "diagnosis_code, procedure_code, place_of_service "
        "FROM _fact_claims"
    )
    dw.unregister("_fact_claims")
    logger.info("fact_claims: loaded %d rows", len(df))


def _load_summary_csv(dw: duckdb.DuckDBPyConnection, table: str, path: str) -> None:
    """Drop and recreate *table* from *path*, letting DuckDB infer the schema."""
    df = pd.read_csv(path)
    dw.register(f"_{table}", df)
    dw.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM _{table}")  # noqa: S608  # nosec
    dw.unregister(f"_{table}")
    count_row = dw.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608  # nosec
    count = int(count_row[0]) if count_row else 0
    logger.info("%s: loaded %d rows from %s", table, count, path)


def run_quality_checks(dw: duckdb.DuckDBPyConnection) -> dict:
    """Run basic DW quality checks and return a result dictionary.

    Checks performed:
    - non-empty dimensional tables
    - uniqueness of `fact_claims.claim_id`
    - referential integrity between `fact_claims` and dimensions
    - no NULLs in primary key columns
    Raises RuntimeError on failure.
    """
    results = {}

    def _count(q):
        return int(dw.execute(q).fetchone()[0])

    # Basic counts
    results["dim_member_count"] = _count("SELECT COUNT(*) FROM dim_member")
    results["dim_provider_count"] = _count("SELECT COUNT(*) FROM dim_provider")
    results["dim_date_count"] = _count("SELECT COUNT(*) FROM dim_date")
    results["fact_claims_count"] = _count("SELECT COUNT(*) FROM fact_claims")

    # PK uniqueness
    dup_claims = _count("SELECT COUNT(*) - COUNT(DISTINCT claim_id) FROM fact_claims")
    results["fact_claims_dup_claim_id"] = dup_claims

    # FK referential integrity
    missing_members = _count(
        "SELECT COUNT(*) FROM fact_claims f LEFT JOIN dim_member m ON f.member_id = m.member_id WHERE m.member_id IS NULL"
    )
    missing_providers = _count(
        "SELECT COUNT(*) FROM fact_claims f LEFT JOIN dim_provider p ON f.provider_id = p.provider_id WHERE p.provider_id IS NULL"
    )
    # A source with no dates at all leaves every date_key empty. A few empty ones are an error.
    missing_dates = _count(
        "SELECT COUNT(*) FROM fact_claims f LEFT JOIN dim_date d ON f.date_key = d.date_key "
        "WHERE d.date_key IS NULL AND (SELECT COUNT(date_key) FROM fact_claims) > 0"
    )
    results["missing_member_refs"] = missing_members
    results["missing_provider_refs"] = missing_providers
    results["missing_date_refs"] = missing_dates

    # Null PKs
    null_member_pk = _count("SELECT COUNT(*) FROM dim_member WHERE member_id IS NULL")
    null_provider_pk = _count("SELECT COUNT(*) FROM dim_provider WHERE provider_id IS NULL")
    null_date_pk = _count("SELECT COUNT(*) FROM dim_date WHERE date_key IS NULL")
    results["null_member_pk"] = null_member_pk
    results["null_provider_pk"] = null_provider_pk
    results["null_date_pk"] = null_date_pk

    # Delegate evaluation to a smaller helper to keep complexity manageable
    _evaluate_quality_results(results)
    results["status"] = "ok"
    return results


def _cents(amount) -> int:
    """Return *amount* in whole cents, so totals compare exactly instead of as floats."""
    return round(float(amount or 0) * 100)


def unmatched_totals(dw: duckdb.DuckDBPyConnection, engine: Engine, output_dir: str) -> list[str]:
    """Compare claim count and paid total in Postgres with fact_claims and each transform CSV.

    Totals are compared in whole cents. Returns one message per output that differs
    (empty list = all match).
    """
    totals_sql = "SELECT COUNT(*) AS claims, COALESCE(SUM(paid_amount), 0) AS paid_total FROM "
    source = pd.read_sql(totals_sql + "insurance.claim", engine).iloc[0]
    claims, paid = int(source["claims"]), _cents(source["paid_total"])

    found = {"fact_claims": dw.execute(totals_sql + "fact_claims").fetchone() or (0, 0)}
    for name in _TRANSFORM_FILES:
        df = pd.read_csv(os.path.join(output_dir, name))
        found[name] = (df["claims"].sum(), df["paid_total"].sum())

    return [
        f"{name} has {int(n):,} claims and {_cents(total) / 100:,.2f} paid; "
        f"PostgreSQL has {claims:,} and {paid / 100:,.2f}"
        for name, (n, total) in found.items()
        if int(n) != claims or _cents(total) != paid
    ]


class QualityCheckError(RuntimeError):
    """Raised when DW quality checks fail. Carries the counts so they can be saved."""

    def __init__(self, results: dict, failures: list[str]):
        super().__init__("DW quality checks failed: " + "; ".join(failures))
        self.results = results
        self.failures = failures


def _evaluate_quality_results(results: dict) -> None:
    """Evaluate DW quality counts and raise QualityCheckError on failures.

    This function delegates detailed checks to smaller helpers to keep per-function complexity low
    for static analysis tools.
    """
    failures = []
    failures.extend(_evaluate_basic_counts(results))
    failures.extend(_evaluate_references(results))

    if failures:
        raise QualityCheckError(results, failures)


def _evaluate_basic_counts(results: dict) -> list:
    """Check basic table counts and PK uniqueness/nulls.

    Returns a list of failure messages.
    """
    failures = []
    if results.get("dim_member_count", 0) == 0:
        failures.append("dim_member is empty")
    if results.get("dim_date_count", 0) == 0:
        failures.append("dim_date is empty")
    if results.get("fact_claims_count", 0) == 0:
        failures.append("fact_claims is empty")
    if results.get("fact_claims_dup_claim_id", 0) > 0:
        failures.append("duplicate claim_id in fact_claims")
    if results.get("null_member_pk", 0) > 0 or results.get("null_provider_pk", 0) > 0:
        failures.append("NULL primary keys found in dimensions")
    if results.get("null_date_pk", 0) > 0:
        failures.append("NULL primary keys found in dim_date")
    return failures


def _evaluate_references(results: dict) -> list:
    """Check referential integrity failures and return messages."""
    failures = []
    if results.get("missing_member_refs", 0) > 0:
        failures.append("fact_claims contains member_id values not present in dim_member")
    if results.get("missing_provider_refs", 0) > 0:
        failures.append("fact_claims contains provider_id values not present in dim_provider")
    if results.get("missing_date_refs", 0) > 0:
        failures.append(
            "fact_claims contains date_key values not present in dim_date, which covers "
            f"{FIRST_DATE.date()} to one year after the run date"
        )
    return failures


def load_summaries(dw: duckdb.DuckDBPyConnection, output_dir: str = "outputs") -> None:
    """Create or replace the summary tables from existing CSV transform outputs.

    Parameters
    ----------
    output_dir:
        Directory containing the CSV files produced by ``src.transform``.
        Defaults to ``"outputs"``; pass a client-specific path (e.g.
        ``"outputs/client_a"``) to load per-client summaries.
    """
    _load_summary_csv(dw, "summary_kpis", os.path.join(output_dir, "kpis.csv"))
    _load_summary_csv(dw, "summary_monthly", os.path.join(output_dir, "monthly.csv"))
    _load_summary_csv(dw, "summary_paid_to_billed", os.path.join(output_dir, "paid_to_billed.csv"))
    _load_summary_csv(dw, "summary_network", os.path.join(output_dir, "network_summary.csv"))
    _load_summary_csv(dw, "summary_provider", os.path.join(output_dir, "provider_summary.csv"))
    _load_summary_csv(dw, "summary_condition", os.path.join(output_dir, "condition_summary.csv"))


def run_dw_load(
    path: str = _DEFAULT_DW_PATH,
    report_dir: str = _DEFAULT_REPORT_DIR,
    output_dir: str = "outputs",
    run_date: pd.Timestamp | str | None = None,
) -> None:
    """Orchestrate the full DW load: dimensions → fact table → summary tables.

    Parameters
    ----------
    path:
        Path for the DuckDB warehouse file.
    report_dir:
        Directory where the DW QA JSON report is written.
    output_dir:
        Directory containing the CSV transform outputs to load into summary tables.
        Defaults to ``"outputs"``; pass a client-specific path (e.g.
        ``"outputs/client_a"``) for per-client warehouse files.
    run_date:
        Date the run is for: sets age bands in ``dim_member`` and the end of
        ``dim_date``. Defaults to ``$RUN_DATE``, else today (see ``src.run_date``).
    """
    as_of = resolve_run_date(run_date)
    engine = get_engine()
    dw = get_dw_conn(path)
    try:
        # All-or-nothing: every table is replaced inside one transaction, and the
        # quality checks run before COMMIT. A failure at any step, including a
        # failed check, rolls back and leaves the previous load in place.
        dw.execute("BEGIN TRANSACTION")
        try:
            _load_all(dw, engine, as_of, output_dir)
            results = run_quality_checks(dw)
            differences = unmatched_totals(dw, engine, output_dir)
            results["unmatched_totals"] = len(differences)
            if differences:
                raise QualityCheckError(results, differences)
        except QualityCheckError as exc:
            dw.execute("ROLLBACK")
            # Save the failing counts first, so the failure alert can say
            # which checks failed and what to do about them.
            _write_qa_report(
                {**exc.results, "status": "failed", "failures": exc.failures},
                report_dir=report_dir,
                run_date=as_of,
            )
            logger.exception("DW quality checks failed; previous load kept")
            raise
        except Exception:
            dw.execute("ROLLBACK")
            logger.exception("DW load failed; rolled back, previous load kept")
            raise
        dw.execute("COMMIT")
        _write_qa_report(results, report_dir=report_dir, run_date=as_of)
        logger.info("DW load complete → %s", path)
        logger.info("DW quality checks: %s", results)
    finally:
        dw.close()


def _load_all(
    dw: duckdb.DuckDBPyConnection, engine: Engine, as_of: pd.Timestamp, output_dir: str
) -> None:
    """Replace every DW table, in dependency order. Runs inside the caller's transaction."""
    load_dim_member(dw, engine, as_of)
    load_dim_provider(dw, engine)
    load_dim_date(dw, as_of)
    load_fact_claims(dw, engine)
    load_summaries(dw, output_dir=output_dir)


def _write_qa_report(
    results: dict,
    report_dir: str = _DEFAULT_REPORT_DIR,
    run_date: pd.Timestamp | None = None,
) -> None:
    """Persist quality-check results as a timestamped JSON file in *report_dir*.

    The run date is saved beside the checks, so a rerun for a past day can be told
    apart from the nightly run that wrote the same file.
    """
    os.makedirs(report_dir, exist_ok=True)
    payload = {
        "generated_at": datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "run_date": run_date.date().isoformat() if run_date is not None else None,
        "checks": results,
    }
    dest = os.path.join(report_dir, "dw_quality.json")
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    logger.info("DW QA report written → %s", dest)


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point. Paths must stay inside the project folder."""
    ap = argparse.ArgumentParser(description="Load the insurance DuckDB data warehouse.")
    ap.add_argument(
        "--dw-path",
        default=os.getenv("DW_PATH", _DEFAULT_DW_PATH),
        help="Path to the DuckDB warehouse file (default: outputs/insurance_dw.duckdb).",
    )
    ap.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory containing transform CSV outputs to load into summary tables "
        "(default: outputs).",
    )
    ap.add_argument(
        "--report-dir",
        default=_DEFAULT_REPORT_DIR,
        help="Directory where the DW QA JSON report is written (default: build/reports).",
    )
    add_run_date_argument(ap)
    args = ap.parse_args(argv)
    run_dw_load(
        safe_path(args.dw_path),
        report_dir=safe_path(args.report_dir),
        output_dir=safe_path(args.output_dir),
        run_date=args.run_date,
    )


if __name__ == "__main__":
    main()
