"""What a source file must hold after its columns are mapped, for client and Kaggle files alike.

Each check returns one message per broken rule, naming the column and the first few CSV
lines, so a bad file stops the load with every problem listed at once.
"""

from __future__ import annotations

import pandas as pd

from .run_date import FIRST_DATE, last_date, resolve_run_date

# Kinds: "id" (any non-blank value), "text", "number", "date", "flag" (yes/no).
REQUIRED: dict[str, dict[str, str]] = {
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
OPTIONAL: dict[str, dict[str, str]] = {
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
FLAGS = {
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


class SourceFileError(ValueError):
    """A source file does not match its contract. Names the source, the file and each column."""

    def __init__(self, source: str, filepath: str, problems: list[str]):
        self.filepath = filepath
        self.problems = problems
        lines = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"{source}, file '{filepath}' is not usable:\n{lines}")


def kinds(role: str) -> dict[str, str]:
    """Return every schema column of *role* with its kind."""
    return {**OPTIONAL.get(role, {}), **REQUIRED.get(role, {})}


def blank(series: pd.Series) -> pd.Series:
    """Return a mask of values that are missing or only spaces."""
    return series.isna() | (series.astype(str).str.strip() == "")


def bad_rows(series: pd.Series, kind: str, date_format: str) -> pd.Series:
    """Return a boolean mask of values that are present but not of *kind*."""
    present = ~blank(series)
    if kind == "number":
        parsed = pd.to_numeric(series, errors="coerce")
    elif kind == "date":
        parsed = pd.to_datetime(series, errors="coerce", format=date_format)
    elif kind == "flag":
        parsed = series.astype(str).str.strip().str.lower().map(FLAGS)
    else:
        return pd.Series(False, index=series.index)
    return present & parsed.isna()


def describe(series: pd.Series, mask: pd.Series) -> str:
    """Name the first few offending CSV lines (header is line 1) and their values."""
    hits = series[mask].head(_MAX_EXAMPLES)
    return ", ".join(f"line {i + 2}: {v!r}" for i, v in hits.items())


def dates_out_of_range(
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
        f"to {last.date()} ({describe(df['service_date'], outside)})"
    ]


def repeated_claims(df: pd.DataFrame) -> list[str]:
    """Return a message if two claims share a ``claim_id`` (blank IDs are not compared)."""
    if "claim_id" not in df.columns:
        return []
    ids = df["claim_id"].astype("string").str.strip().replace("", pd.NA)
    repeated = ids.notna() & ids.duplicated()
    if not repeated.any():
        return []
    return [
        f"column 'claim_id' repeats an earlier claim on {int(repeated.sum())} row(s) "
        f"({describe(df['claim_id'], repeated)})"
    ]


def coverage_ends_before_it_starts(df: pd.DataFrame, date_format: str) -> list[str]:
    """Return a message if a member's termination date is before their effective date."""
    if not {"effective_date", "termination_date"} <= set(df.columns):
        return []
    start = pd.to_datetime(df["effective_date"], errors="coerce", format=date_format)
    end = pd.to_datetime(df["termination_date"], errors="coerce", format=date_format)
    backwards = end < start
    if not backwards.any():
        return []
    return [
        f"column 'termination_date' is before 'effective_date' on {int(backwards.sum())} row(s) "
        f"({describe(df['termination_date'], backwards)})"
    ]


def check_contract(
    df: pd.DataFrame,
    role: str,
    date_format: str,
    run_date: pd.Timestamp | str | None,
    required: dict[str, str] | None = None,
) -> list[str]:
    """Return one message per broken rule for a mapped *role* frame (empty list = OK).

    *required* defaults to the client file contract. A source with fewer columns,
    such as a Kaggle file, passes its own smaller set; every column it does have
    is still type-checked.
    """
    required = REQUIRED.get(role, {}) if required is None else required
    problems = [
        f"column '{col}' is missing (required {kind})"
        for col, kind in required.items()
        if col not in df.columns
    ]
    for col in required:
        if col in df.columns:
            empty = blank(df[col])
            if empty.any():
                problems.append(
                    f"column '{col}' has {int(empty.sum())} empty value(s) "
                    f"({describe(df[col], empty)})"
                )
    for col, kind in kinds(role).items():
        if col in df.columns:
            bad = bad_rows(df[col], kind, date_format)
            if bad.any():
                problems.append(
                    f"column '{col}' has {int(bad.sum())} value(s) that are not a {kind} "
                    f"({describe(df[col], bad)})"
                )
    if role == "claims":
        problems += repeated_claims(df) + dates_out_of_range(df, date_format, run_date)
    if role == "members":
        problems += coverage_ends_before_it_starts(df, date_format)
    return problems
