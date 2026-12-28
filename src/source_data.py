"""What the source file supplied, so reports show only real data and its own names.

A column the source does not have stays empty in PostgreSQL and in the summary CSVs.
Reports leave out empty columns, and leave out a whole summary when its subject is empty.
The amount keeps the source's name (``charges``, ``Billing Amount``), because a charge is
not a payment. ``load.py`` stores that name as the comment on ``insurance.claim.paid_amount``.
"""

from __future__ import annotations

import json
import os

import pandas as pd
from sqlalchemy import Column, MetaData, Numeric, Table, inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.schema import SetColumnComment

_AMOUNT_COLUMN = "paid_amount"
_AMOUNT_FILE = "amount_name.txt"
DEFAULT_AMOUNT = "paid amount"

# The column each summary is about. Without it there is nothing to report.
_SUBJECT = {
    "monthly": "month",
    "paid_to_billed": "billed_total",
    "network_summary": "in_network",
    "diagnosis_summary": "diagnosis_code",
    "provider_summary": "source_id",
    "condition_summary": "condition",
}


def amount_name(claims_map: dict[str, str]) -> str:
    """Return the source's own name for the paid amount, given its claims column map."""
    for source, target in claims_map.items():
        if target == _AMOUNT_COLUMN:
            return source.replace("_", " ").lower()
    return DEFAULT_AMOUNT


def store_amount_name(con: Connection, name: str) -> None:
    """Save *name* in PostgreSQL as the comment on ``insurance.claim.paid_amount``."""
    column = Column(_AMOUNT_COLUMN, Numeric, comment=name)
    Table("claim", MetaData(), column, schema="insurance")
    con.execute(SetColumnComment(column))


def export_amount_name(engine: Engine, output_dir: str) -> None:
    """Copy the stored amount name into *output_dir*, where the reports read it."""
    columns = inspect(engine).get_columns("claim", schema="insurance")
    comment = next(c.get("comment") for c in columns if c["name"] == _AMOUNT_COLUMN)
    with open(os.path.join(output_dir, _AMOUNT_FILE), "w", encoding="utf-8") as fh:
        fh.write(comment or DEFAULT_AMOUNT)


def read_amount_name(output_dir: str) -> str:
    """Return the amount name saved in *output_dir*, or "paid amount" if there is none."""
    path = os.path.join(output_dir, _AMOUNT_FILE)
    if not os.path.exists(path):
        return DEFAULT_AMOUNT
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def not_supplied(summary: str, df: pd.DataFrame | None) -> bool:
    """Return True if the source has no data for what *summary* is about."""
    subject = _SUBJECT.get(summary)
    return df is not None and not df.empty and subject in df and bool(df[subject].isna().all())


def supplied_columns(df: pd.DataFrame, amount: str) -> pd.DataFrame:
    """Drop the columns the source did not supply and name the amounts as the source does."""
    empty = [c for c in df.columns if len(df) and df[c].isna().all()]
    names = {
        "paid_total": f"Total {amount}",
        "paid_avg": f"Average {amount}",
        "paid_per_member": f"{amount.capitalize()} per member",
    }
    return df.drop(columns=empty).rename(columns=names)


def read_data_check(output_dir: str) -> tuple[bool, str] | None:
    """Say whether the figures match the loaded data, from the checks src/dw_load.py saved.

    Returns (passed, message), or None when the checks have not run.
    """
    path = os.path.join(output_dir, "dw_quality.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        checks = json.load(fh)["checks"]
    if checks["status"] != "ok" or checks.get("unmatched_totals") != 0:
        return False, "Data check failed: these figures are under review and may change."
    return True, (
        f"Data check passed: the {checks['fact_claims_count']:,} claims and "
        f"total {read_amount_name(output_dir)} behind these charts match the loaded data."
    )
