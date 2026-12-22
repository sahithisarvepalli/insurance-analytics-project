"""Client CSV ingestion — load and map client-supplied CSV files to the pipeline schema.

Usage
-----
1. Create a client config YAML under ``config/clients/<client_id>.yaml`` that
   specifies the CSV file path and column mappings::

       client_id: acme
       client_name: "Acme Health Plans"
       files:
         claims: data/clients/acme/claims.csv
       column_map:
         claims:
           charge_amt: paid_amount
           patient_id: member_id
       ignore_columns:      # source columns to drop on purpose (anything else unmapped fails)
         claims: [copay_amt]
       date_format: "%d/%m/%Y"   # optional; default ISO8601 (2023-01-31)

   A file with a missing required column, an unexpected column, a value of the
   wrong type or a repeated ``claim_id`` raises ``ClientFileError`` naming the client, file and column.

   An optional column the client does not send stays empty.

2. Run the loader::

       python -m src.load --client-config config/clients/acme.yaml
"""

from __future__ import annotations

import logging
import os

import pandas as pd
import yaml

from .kaggle_ingest import (
    _ensure_claims_keys,
    _validate_member_fk,
    _validate_provider_fk,
)
from .run_date import FIRST_DATE, last_date, resolve_run_date
from .source_data import amount_name

logger = logging.getLogger(__name__)

# ────────────────────────────────────────────────────────────────────────────
# File contract: what each client file must contain after column mapping.
# Kinds: "id" (any non-blank value), "text", "number", "date", "flag" (yes/no).
# ────────────────────────────────────────────────────────────────────────────
_REQUIRED: dict[str, dict[str, str]] = {
    "claims": {
        "member_id": "id",
        "provider_id": "id",
        "service_date": "date",
        "diagnosis_code": "text",
        "procedure_code": "text",
        "paid_amount": "number",
    },
    "members": {"member_id": "id"},
    "providers": {"provider_id": "id"},
}
_OPTIONAL: dict[str, dict[str, str]] = {
    "claims": {
        "claim_id": "id",
        "billed_amount": "number",
        "allowed_amount": "number",
        "place_of_service": "text",
        "gender": "text",
        "region": "text",
        "age": "number",
        "smoker": "flag",
    },
    "members": {
        "person_id": "id",
        "dob": "date",
        "gender": "text",
        "region": "text",
        "smoker": "flag",
        "effective_date": "date",
        "termination_date": "date",
    },
    "providers": {"specialty": "text", "in_network": "flag", "region": "text"},
}
_FLAGS = {
    "true": True,
    "t": True,
    "yes": True,
    "y": True,
    "1": True,
    "false": False,
    "f": False,
    "no": False,
    "n": False,
    "0": False,
}
_MAX_EXAMPLES = 3


class ClientFileError(ValueError):
    """A client file does not match its contract. Names the client, the file and each column."""

    def __init__(self, client_id: str, filepath: str, problems: list[str]):
        self.client_id = client_id
        self.filepath = filepath
        self.problems = problems
        lines = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"Client '{client_id}', file '{filepath}' is not usable:\n{lines}")


def _parse_client_config(
    config_path: str,
) -> tuple[str, str, dict, dict, dict]:
    """Read *config_path* and return
    ``(client_id, client_name, files, col_maps, options)``.

    ``options`` holds ``ignore_columns`` (``{role: [col, ...]}``, default empty) and
    ``date_format`` (default ``"ISO8601"``).

    Raises
    ------
    ValueError
        If ``client_id`` or ``files`` is missing, or the config sets ``defaults``.
    """
    with open(config_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)

    if not isinstance(cfg, dict):
        raise ValueError(
            f"Client config '{config_path}' is not a valid YAML mapping "
            f"(got {type(cfg).__name__ if cfg is not None else 'empty file'})."
        )

    client_id: str = cfg.get("client_id") or ""
    if not client_id:
        raise ValueError(f"Client config '{config_path}' is missing required field 'client_id'.")
    client_name: str = cfg.get("client_name", client_id)
    files: dict = cfg.get("files", {})
    col_maps: dict = cfg.get("column_map", {})
    if cfg.get("defaults"):
        raise ValueError(
            f"Client config '{config_path}' sets 'defaults'. Values must come from the "
            "client's file; a column the client does not send stays empty."
        )
    options = {
        "ignore_columns": cfg.get("ignore_columns") or {},
        "date_format": cfg.get("date_format", "ISO8601"),
    }

    if not files:
        raise ValueError(
            f"Client config '{config_path}' has no 'files' section. "
            "At minimum, a 'claims' file must be configured."
        )

    return client_id, client_name, files, col_maps, options


def _bad_rows(series: pd.Series, kind: str, date_format: str) -> pd.Series:
    """Return a boolean mask of values that are present but not of *kind*."""
    present = series.notna() & (series.astype(str).str.strip() != "")
    if kind == "number":
        parsed = pd.to_numeric(series, errors="coerce")
    elif kind == "date":
        parsed = pd.to_datetime(series, errors="coerce", format=date_format)
    elif kind == "flag":
        parsed = series.astype(str).str.strip().str.lower().map(_FLAGS)
    else:
        return pd.Series(False, index=series.index)
    return present & parsed.isna()


def _describe(series: pd.Series, mask: pd.Series) -> str:
    """Name the first few offending CSV lines (header is line 1) and their values."""
    hits = series[mask].head(_MAX_EXAMPLES)
    return ", ".join(f"line {i + 2}: {v!r}" for i, v in hits.items())


def _dates_out_of_range(
    df: pd.DataFrame, date_format: str, run_date: pd.Timestamp | str | None
) -> list[str]:
    """Return a message if a claim is dated outside the range the warehouse covers."""
    if "service_date" not in df.columns:
        return []
    dates = pd.to_datetime(df["service_date"], errors="coerce", format=date_format)
    last = last_date(resolve_run_date(run_date))
    outside = (dates < FIRST_DATE) | (dates > last)
    if not outside.any():
        return []
    return [
        f"column 'service_date' has {int(outside.sum())} date(s) outside {FIRST_DATE.date()} "
        f"to {last.date()} ({_describe(df['service_date'], outside)})"
    ]


def _check_contract(
    df: pd.DataFrame, role: str, date_format: str, run_date: pd.Timestamp | str | None
) -> list[str]:
    """Return one message per broken rule for a mapped *role* frame (empty list = OK)."""
    required = _REQUIRED.get(role, {})
    kinds = {**_OPTIONAL.get(role, {}), **required}
    problems = [
        f"column '{col}' is missing (required {kind})"
        for col, kind in required.items()
        if col not in df.columns
    ]
    for col in required:
        if col in df.columns:
            blank = df[col].isna() | (df[col].astype(str).str.strip() == "")
            if blank.any():
                problems.append(
                    f"column '{col}' has {int(blank.sum())} empty value(s) "
                    f"({_describe(df[col], blank)})"
                )
    for col, kind in kinds.items():
        if col in df.columns:
            bad = _bad_rows(df[col], kind, date_format)
            if bad.any():
                problems.append(
                    f"column '{col}' has {int(bad.sum())} value(s) that are not a {kind} "
                    f"({_describe(df[col], bad)})"
                )
    if role == "claims":
        problems += _repeated_claims(df) + _dates_out_of_range(df, date_format, run_date)
    return problems


def _repeated_claims(df: pd.DataFrame) -> list[str]:
    """Return a message if two claims share a ``claim_id`` (blank IDs are not compared).

    Checked here because load.py drops claim_id and lets PostgreSQL number the rows.
    """
    if "claim_id" not in df.columns:
        return []
    ids = df["claim_id"].astype("string").str.strip().replace("", pd.NA)
    repeated = ids.notna() & ids.duplicated()
    if not repeated.any():
        return []
    return [
        f"column 'claim_id' repeats an earlier claim on {int(repeated.sum())} row(s) "
        f"({_describe(df['claim_id'], repeated)})"
    ]


def _load_client_role_files(
    client_id: str,
    files: dict,
    col_maps: dict,
    options: dict | None = None,
    run_date: pd.Timestamp | str | None = None,
) -> dict[str, pd.DataFrame]:
    """Read each configured CSV, map its columns, and check it against the file contract.

    A file fails loudly instead of being patched up:

    - **missing column**: a required column is absent after mapping.
    - **extra column**: a column that is not mapped, not a standard name and not
      listed under ``ignore_columns`` for that role. A new column usually means
      the client changed its layout, so someone should look before loading.
    - **wrong type**: a number or date column holds a value that does not parse,
      or a required column has blank values.
    - **impossible date**: a claim dated before 1990 or more than a year after the run date.
    - **repeated claim**: two claims rows have the same ``claim_id``, which would
      count the claim twice.

    Every problem in a file is reported at once, each naming its column.

    Parameters
    ----------
    client_id:
        Used in error messages.
    files:
        ``{role: filepath}`` pairs, e.g. ``{"claims": "data/clients/acme/claims.csv"}``.
    col_maps:
        Per-role column rename maps ``{role: {src_col: tgt_col}}``.
    options:
        ``ignore_columns`` (``{role: [col, ...]}``, source columns to drop on
        purpose) and ``date_format`` (default ``"ISO8601"``, which accepts
        ``2023-01-31`` style dates), as returned by ``_parse_client_config``.
    run_date:
        Date the run is for. Defaults to ``$RUN_DATE``, else today.

    Raises
    ------
    FileNotFoundError
        If a configured file does not exist.
    ClientFileError
        If a file breaks the contract.
    """
    ignore_columns = (options or {}).get("ignore_columns") or {}
    date_format = (options or {}).get("date_format", "ISO8601")
    result: dict[str, pd.DataFrame] = {}
    for role, filepath in files.items():
        if not os.path.exists(filepath):
            raise FileNotFoundError(
                f"Expected client file '{filepath}' not found. "
                "Check the 'files' section in the client config."
            )
        # Read as text so a stray "N/A" in an amount column is caught here, not cast to NaN.
        df = pd.read_csv(filepath, dtype=str, keep_default_na=False, na_values=[""])
        ignored = set(ignore_columns.get(role, []))
        problems = _unknown_columns(df, role, col_maps.get(role, {}), ignored)
        df = df.drop(columns=[c for c in df.columns if c in ignored])
        df = df.rename(columns=col_maps.get(role, {}))
        problems += _check_contract(df, role, date_format, run_date)
        if problems:
            raise ClientFileError(client_id, filepath, problems)
        result[role] = _cast(df, role, date_format)
        logger.info("Loaded %d rows for role '%s' from %s", len(df), role, filepath)
    return result


def _unknown_columns(df: pd.DataFrame, role: str, col_map: dict, ignored: set) -> list[str]:
    """Columns the config does not account for: not mapped, not standard, not ignored."""
    known = set(col_map) | set(_REQUIRED.get(role, {})) | set(_OPTIONAL.get(role, {})) | ignored
    return [
        f"column '{col}' is not in the client config (map it, or list it under "
        f"ignore_columns.{role})"
        for col in df.columns
        if col not in known
    ]


def _cast(df: pd.DataFrame, role: str, date_format: str) -> pd.DataFrame:
    """Convert checked number and date columns from text to their real types."""
    kinds = {**_OPTIONAL.get(role, {}), **_REQUIRED.get(role, {})}
    for col, kind in kinds.items():
        if col not in df.columns:
            continue
        if kind == "number":
            df[col] = pd.to_numeric(df[col])
        elif kind == "date":
            df[col] = pd.to_datetime(df[col], format=date_format)
        elif kind == "flag":
            df[col] = df[col].str.strip().str.lower().map(_FLAGS).astype("boolean")
    return df


def client_amount_name(config_path: str) -> str:
    """Return the client's own name for the paid amount, such as ``charge amt``."""
    col_maps = _parse_client_config(config_path)[3]
    return amount_name(col_maps.get("claims", {}))


def load_client_data(
    config_path: str, run_date: pd.Timestamp | str | None = None
) -> dict[str, pd.DataFrame]:
    """Load and map a client's CSV files to the pipeline schema.

    Reads *config_path* to determine file paths and column mappings.  Members
    and providers are derived automatically from claims data when separate files
    are not configured.

    Parameters
    ----------
    config_path:
        Path to a client YAML config file (e.g. ``config/clients/client_a.yaml``).
    run_date:
        Date the run is for. When members are derived from an ``age`` column,
        their date of birth is worked out back from this date.

    Returns
    -------
    dict[str, pd.DataFrame]
        Keys are ``"members"``, ``"providers"``, and ``"claims"``.

    Raises
    ------
    ValueError
        If ``files`` is missing or no ``claims`` file is configured.
    FileNotFoundError
        If a configured CSV file does not exist on disk.
    ClientFileError
        If a file has a missing, extra or wrongly typed column, or repeats a claim_id.
    """
    client_id, client_name, files, col_maps, options = _parse_client_config(config_path)
    logger.info("Loading data for client '%s' (%s)", client_name, client_id)

    result = _load_client_role_files(client_id, files, col_maps, options, run_date)

    if "claims" not in result:
        raise ValueError(
            "Client config must include at least a 'claims' file mapping. "
            "Check the 'files' section in the client config."
        )

    result = _ensure_claims_keys(result, run_date)

    if "members" in files:
        _validate_member_fk(result)
    if "providers" in files:
        _validate_provider_fk(result)

    return result
