"""One run date for the whole pipeline, so a rerun gives the same files.

Every step that needs "today" (member age, age band, the end of ``dim_date``)
asks this module instead of reading the clock. The run date comes from, in order:

1. ``--run-date YYYY-MM-DD`` on the command line,
2. the ``RUN_DATE`` environment variable (Airflow sets it to the run's logical date),
3. today's date, as a fallback for local runs.

Rerunning 8 December's job on 10 December with ``RUN_DATE=2026-12-08`` gives the
same age bands and the same files as the original run.
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime

import pandas as pd

from .utils import logger

RUN_DATE_ENV = "RUN_DATE"
_FORMAT = "%Y-%m-%d"


def _today() -> pd.Timestamp:
    """Today's date at midnight. Kept separate so tests can replace the clock."""
    return pd.Timestamp.now().normalize()


def resolve_run_date(value: str | pd.Timestamp | None = None) -> pd.Timestamp:
    """Return the run date as a midnight ``pd.Timestamp``.

    *value* wins over ``RUN_DATE``, which wins over today. A malformed date
    raises ``ValueError`` instead of quietly falling back to today, because a
    silent fallback is exactly the bug this module removes.
    """
    if isinstance(value, pd.Timestamp):
        return value.normalize()
    raw = value or os.getenv(RUN_DATE_ENV)
    if not raw:
        today = _today()
        logger.info("No run date given; using today (%s)", today.date())
        return today
    try:
        parsed = datetime.strptime(raw, _FORMAT)
    except ValueError:
        raise ValueError(f"Run date must be YYYY-MM-DD, got {raw!r}") from None
    return pd.Timestamp(parsed)


# dim_date covers this date to one year after the run date. Claims dated outside it are errors.
FIRST_DATE = pd.Timestamp(1990, 1, 1)


def last_date(run_date: pd.Timestamp) -> pd.Timestamp:
    """Return the last date the warehouse covers for a run on *run_date*."""
    # DateOffset maps 29 Feb to 28 Feb next year; date.replace(year=...) raised on 29 Feb.
    return run_date + pd.DateOffset(years=1)


def age_on(dob: pd.Series, run_date: pd.Timestamp) -> pd.Series:
    """Age in whole years on *run_date*: birthdays passed, as sas-analytics-project counts it.

    Whole days // 365 ignored leap days and made people a year older up to age/4 days early.
    """
    not_yet = (dob.dt.month > run_date.month) | (
        (dob.dt.month == run_date.month) & (dob.dt.day > run_date.day)
    )
    return run_date.year - dob.dt.year - not_yet.astype(int)


def age_band(age: pd.Series) -> pd.Series:
    """Return the reporting age band for each age; an unknown age has no band."""
    return pd.cut(
        age,
        bins=[0, 18, 30, 45, 60, 200],
        labels=["0-18", "19-30", "31-45", "46-60", "61+"],
        include_lowest=True,
    )


def add_run_date_argument(parser: argparse.ArgumentParser) -> None:
    """Add the shared ``--run-date`` option to a step's command line."""
    parser.add_argument(
        "--run-date",
        default=None,
        help=f"Date the run is for, YYYY-MM-DD. Default: ${RUN_DATE_ENV}, else today.",
    )
