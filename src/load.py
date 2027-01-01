"""Load insurance data (Kaggle or client CSV) into the PostgreSQL database."""

import argparse
from importlib import resources

import pandas as pd
from sqlalchemy import inspect, text

from .client_ingest import client_amount_name, load_client_data
from .kaggle_ingest import kaggle_amount_name, load_kaggle_data
from .paths import safe_path
from .run_date import add_run_date_argument
from .source_data import store_amount_name
from .utils import get_engine, logger

_SCHEMA = "insurance"
_IF_EXISTS = "append"

# DDL widths of the text columns. A longer value is an error: cutting it could merge two regions.
_WIDTHS = {
    "diagnosis_code": 8,
    "procedure_code": 8,
    "place_of_service": 20,
    "gender": 10,
    "region": 50,
    "specialty": 80,
    "person_id": 50,
    "source_id": 50,
    "source_claim_id": 50,
    "condition": 50,
}


def _read_ddl() -> str:
    """Return the canonical DDL SQL bundled with the package."""
    ref = resources.files("src.sql").joinpath("ddl_create_tables.sql")
    return ref.read_text(encoding="utf-8")


def _apply_ddl(con) -> None:
    """Drop and recreate the insurance schema using the canonical DDL file."""
    con.execute(text(f"DROP SCHEMA IF EXISTS {_SCHEMA} CASCADE;"))
    ddl = _read_ddl()
    for stmt in ddl.split(";"):
        stmt = stmt.strip()
        if stmt:
            con.execute(text(stmt))


def _table_columns(con, table: str) -> list:
    """Return column names for *table* by reflecting the live DB schema."""
    return [col["name"] for col in inspect(con).get_columns(table, schema=_SCHEMA)]


def load_from_kaggle(
    config_path: str = "config/kaggle.yaml",
    active_dataset: str | None = None,
    run_date: str | None = None,
) -> None:
    """Download (if needed) a Kaggle dataset and load it into the database.

    Reads dataset configuration and column mappings from *config_path*
    (default: ``config/kaggle.yaml``).  Kaggle credentials must be available
    via the ``KAGGLE_USERNAME`` / ``KAGGLE_KEY`` environment variables or
    ``~/.kaggle/kaggle.json``.

    Parameters
    ----------
    config_path:
        Path to the Kaggle YAML configuration file.
    active_dataset:
        Override the ``active_dataset`` key in the YAML, e.g.
        ``"healthcare_admissions"`` to select the second dataset without editing
        the config file.
    run_date:
        Date the run is for (``YYYY-MM-DD``); used to derive dates of birth
        from an age column. Defaults to ``$RUN_DATE``, else today.
    """
    dfs = load_kaggle_data(config_path, active_dataset, run_date)
    amount = kaggle_amount_name(config_path, active_dataset)
    _insert_dataframes(
        dfs["members"], dfs["providers"], dfs["claims"], amount, dfs.get("conditions")
    )
    logger.info("Done loading Kaggle data.")


def _map_to_surrogate(dim_df: pd.DataFrame, key: str, fk_df: pd.DataFrame):
    """Map non-numeric external IDs to the BIGINT surrogate keys the canonical DDL expects.

    If a client provides string IDs (eg. 'P01') a numeric mapping is created and
    both the dimension and the claim foreign keys are rewritten.
    Returns ``(dim_df, fk_df)``.
    """
    if key not in dim_df.columns or key not in fk_df.columns:
        return dim_df, fk_df
    # If values are already integer-like, leave alone
    if pd.api.types.is_integer_dtype(dim_df[key]) and pd.api.types.is_integer_dtype(fk_df[key]):
        return dim_df, fk_df

    # If all non-null dimension values are purely numeric strings (e.g. "1001"),
    # preserve their original numeric values instead of assigning new surrogates.
    # "007" and "7" are different members, so IDs that would merge get surrogates.
    numeric_dim = pd.to_numeric(dim_df[key], errors="coerce")
    if (
        numeric_dim.isna().sum() == dim_df[key].isna().sum()
        and numeric_dim.nunique() == dim_df[key].nunique()
    ):
        numeric_fk = pd.to_numeric(fk_df[key], errors="coerce")
        # A key that is not a number, or not in the dimension, would load as NULL or break
        # the foreign key with a database error. Name it instead.
        _raise_on_unmapped_keys(fk_df[key], fk_df[key].notna() & ~numeric_fk.isin(numeric_dim), key)
        dim_df = dim_df.copy()
        dim_df[key] = numeric_dim.astype("Int64")
        fk_df = fk_df.copy()
        fk_df[key] = numeric_fk.astype("Int64")
        return dim_df, fk_df

    # Create consistent mapping based on the dimension's non-null unique values.
    # Use pandas' nullable string dtype so missing values remain missing instead
    # of becoming the literal strings "nan"/"<NA>".
    orig_vals = dim_df[key].astype("string")
    uniques = pd.Series(orig_vals.dropna().unique())
    mapping = {orig: i + 1 for i, orig in enumerate(uniques)}

    fk_ids = fk_df[key].astype("string")
    _raise_on_unmapped_keys(fk_ids, fk_ids.notna() & ~fk_ids.isin(mapping), key)

    dim_df = dim_df.copy()
    dim_df[key] = orig_vals.map(mapping).astype("Int64")

    fk_df = fk_df.copy()
    fk_df[key] = fk_ids.map(mapping).astype("Int64")
    return dim_df, fk_df


def _raise_on_unmapped_keys(fk_ids: pd.Series, missing_mask: pd.Series, key: str) -> None:
    """Raise ValueError naming the foreign keys that *missing_mask* marks as unmapped."""
    if not missing_mask.any():
        return
    # Limit to 100 before materialising to avoid large memory allocation.
    missing_ids = fk_ids[missing_mask].drop_duplicates().head(100).tolist()
    sample = ", ".join(repr(v) for v in missing_ids[:5])
    extra = "" if len(missing_ids) <= 5 else f" (and {len(missing_ids) - 5} more)"
    raise ValueError(
        f"Found unmapped non-null values for foreign key '{key}' while rewriting "
        f"surrogate keys: {sample}{extra}"
    )


def _check_widths(frames: dict[str, pd.DataFrame]) -> None:
    """Raise if a text value is wider than its column, instead of cutting it."""
    for name, df in frames.items():
        for col, width in _WIDTHS.items():
            if col not in df.columns:
                continue
            values = df[col].dropna().astype(str)
            too_long = values[values.str.len() > width]
            if not too_long.empty:
                raise ValueError(
                    f"Column '{col}' in {name} has {len(too_long)} value(s) longer than {width} "
                    f"characters, such as {too_long.iloc[0]!r}. Correct the column map, or widen "
                    "the column in src/sql/ddl_create_tables.sql."
                )


def _insert_dataframes(
    members_df,
    providers_df,
    claims_df,
    amount: str,
    conditions_df: pd.DataFrame | None = None,
) -> None:
    """Apply DDL, trim columns to schema, and insert the DataFrames.

    *amount* is the source's own name for the paid amount. *conditions_df* has one row
    per member and chronic condition, if the source lists them.
    """
    negative = int((claims_df["paid_amount"] < 0).sum()) if "paid_amount" in claims_df else 0
    if negative:
        logger.warning("%d claim(s) have a negative amount; kept as reversals", negative)

    # One transaction: if any step fails, the previous data is still there.
    with get_engine().begin() as con:
        _apply_ddl(con)
        store_amount_name(con, amount)
        member_cols = _table_columns(con, "member")
        provider_cols = _table_columns(con, "provider")
        claim_cols = _table_columns(con, "claim")

        members_df = members_df[[c for c in member_cols if c in members_df.columns]]
        providers_df = providers_df[[c for c in provider_cols if c in providers_df.columns]]
        claims_df = claims_df[[c for c in claim_cols if c in claims_df.columns]]

        providers_df, claims_df = _map_to_surrogate(providers_df, "provider_id", claims_df)
        if conditions_df is None:
            conditions_df = pd.DataFrame(columns=["member_id", "condition"])
        _, conditions_df = _map_to_surrogate(members_df, "member_id", conditions_df)
        members_df, claims_df = _map_to_surrogate(members_df, "member_id", claims_df)

        # claim_id is the warehouse key and Postgres numbers it. The source's own claim ID
        # is kept as source_claim_id, so a published figure can be traced to its file line.
        if "claim_id" in claims_df.columns:
            source_claim_id = claims_df["claim_id"].astype("string").str.strip().replace("", pd.NA)
            claims_df = claims_df.drop(columns=["claim_id"]).assign(source_claim_id=source_claim_id)

        frames = {
            "claims": claims_df,
            "members": members_df,
            "providers": providers_df,
            "conditions": conditions_df,
        }
        _check_widths(frames)

        for table, df in (
            ("member", members_df),
            ("member_condition", conditions_df),
            ("provider", providers_df),
            ("claim", claims_df),
        ):
            df.to_sql(table, con, schema=_SCHEMA, if_exists=_IF_EXISTS, index=False)


def load_from_client_csv(config_path: str, run_date: str | None = None) -> None:
    """Load a client's CSV dataset into the database using a client config file.

    Reads file paths and column mappings from *config_path* (e.g.
    ``config/clients/client_a.yaml``).  No external credentials are required —
    the CSV files must already exist locally at the paths declared in the config.

    Parameters
    ----------
    config_path:
        Path to a client YAML config file under ``config/clients/``.
    run_date:
        Date the run is for (``YYYY-MM-DD``); used to derive dates of birth
        from an age column. Defaults to ``$RUN_DATE``, else today.
    """
    dfs = load_client_data(config_path, run_date)
    amount = client_amount_name(config_path)
    _insert_dataframes(dfs["members"], dfs["providers"], dfs["claims"], amount)
    logger.info("Done loading client CSV data from '%s'.", config_path)


def main(parsed_args):
    """Entry point: load data (Kaggle or client CSV) into the database.

    Config paths must stay inside the project folder.
    """
    if parsed_args.client_config:
        load_from_client_csv(safe_path(parsed_args.client_config), parsed_args.run_date)
    else:
        load_from_kaggle(
            safe_path(parsed_args.kaggle_config),
            parsed_args.kaggle_dataset,
            parsed_args.run_date,
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="Load insurance data (Kaggle or client CSV) into PostgreSQL."
    )
    ap.add_argument(
        "--kaggle-config",
        default="config/kaggle.yaml",
        help="Path to the Kaggle dataset YAML config.",
    )
    ap.add_argument(
        "--kaggle-dataset",
        default=None,
        help="Override active_dataset in the Kaggle config (e.g. 'healthcare_admissions').",
    )
    ap.add_argument(
        "--client-config",
        default=None,
        help="Path to a client CSV YAML config (e.g. config/clients/client_a.yaml). "
        "When provided, client CSV data is loaded instead of Kaggle.",
    )
    add_run_date_argument(ap)
    main(ap.parse_args())
