"""Unit tests for src.run_date: one run date instead of reading the clock in each step."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import duckdb
import pandas as pd
import pytest

from src import dw_load
from src.kaggle_ingest import _derive_members
from src.model import _build_features
from src.run_date import RUN_DATE_ENV, age_band, age_on, client_as_of, resolve_run_date

_DAY = pd.Timestamp("2026-12-08")


@pytest.fixture(autouse=True)
def _no_run_date_env(monkeypatch):
    monkeypatch.delenv(RUN_DATE_ENV, raising=False)


def test_explicit_date_beats_env(monkeypatch):
    monkeypatch.setenv(RUN_DATE_ENV, "2020-01-01")
    assert resolve_run_date("2026-12-08") == _DAY


def test_env_used_when_no_explicit_date(monkeypatch):
    monkeypatch.setenv(RUN_DATE_ENV, "2026-12-08")
    assert resolve_run_date() == _DAY


def test_falls_back_to_today():
    with patch("src.run_date._today", return_value=_DAY):
        assert resolve_run_date() == _DAY


def test_timestamp_is_cut_to_midnight():
    assert resolve_run_date(pd.Timestamp("2026-12-08 17:45")) == _DAY


@pytest.mark.parametrize("bad", ["08-12-2026", "2026-13-01", "20261208", "yesterday"])
def test_malformed_date_fails_instead_of_using_today(bad):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        resolve_run_date(bad)


def test_age_band_edges():
    ages = pd.Series([0, 18, 19, 30, 31, 45, 46, 60, 61, 200, None])
    assert age_band(ages).astype(object).tolist()[:-1] == [
        *["0-18"] * 2,
        *["19-30"] * 2,
        *["31-45"] * 2,
        *["46-60"] * 2,
        *["61+"] * 2,
    ]
    assert age_band(ages).isna().tolist() == [False] * 10 + [True]


def test_age_is_worked_out_on_the_run_date():
    dob = pd.Series(pd.to_datetime(["1996-06-01"]))
    assert age_on(dob, pd.Timestamp("2026-05-15")).iloc[0] == 29
    assert age_on(dob, pd.Timestamp("2026-06-15")).iloc[0] == 30


def test_age_changes_on_the_birthday_not_before():
    # Whole days // 365 made this member 30 a day early: 7 leap days since 1996.
    dob = pd.Series(pd.to_datetime(["1996-12-09", "1996-12-09", None]))
    assert age_on(dob, pd.Timestamp("2026-12-08")).iloc[0] == 29
    assert age_on(dob, pd.Timestamp("2026-12-09")).iloc[1] == 30
    assert pd.isna(age_on(dob, pd.Timestamp("2026-12-09")).iloc[2])


def test_a_leap_day_birthday_counts_from_1_march():
    dob = pd.Series(pd.to_datetime(["2000-02-29"]))
    assert age_on(dob, pd.Timestamp("2026-02-28")).iloc[0] == 25
    assert age_on(dob, pd.Timestamp("2026-03-01")).iloc[0] == 26


def test_a_client_with_old_claims_is_aged_on_its_data_as_of():
    # CI and make pipeline-client both read this, so local runs match CI.
    assert client_as_of("client_c") == "2009-12-31"
    assert client_as_of("client_a") == ""
    assert client_as_of("no_such_client") == ""


def test_a_client_id_cannot_read_a_file_outside_the_clients_folder():
    with pytest.raises(ValueError, match="Path must stay inside"):
        client_as_of("../kaggle")


def test_model_features_ignore_the_clock():
    frame = pd.DataFrame(
        {
            "dob": pd.to_datetime(["1960-01-01", "1996-12-09"] * 10),
            "member_region": ["North", "South"] * 10,
            "in_network": [True, False] * 10,
            "smoker": None,
            "conditions": None,
            "paid_total": [float(i) for i in range(20)],
        }
    )
    with patch("src.run_date._today", return_value=pd.Timestamp("2030-01-01")):
        first, _ = _build_features(frame.copy(), _DAY)
    with patch("src.run_date._today", return_value=pd.Timestamp("2031-06-30")):
        second, _ = _build_features(frame.copy(), _DAY)
    pd.testing.assert_frame_equal(first, second)


def test_derived_dob_depends_on_run_date_not_today():
    claims = pd.DataFrame({"member_id": [1, 2], "age": [30, 45]})
    with patch("src.run_date._today", return_value=pd.Timestamp("2030-01-01")):
        first = _derive_members(claims, _DAY)
    with patch("src.run_date._today", return_value=pd.Timestamp("2031-06-30")):
        second = _derive_members(claims, _DAY)
    pd.testing.assert_series_equal(first["dob"], second["dob"])


def _dw() -> duckdb.DuckDBPyConnection:
    return dw_load.get_dw_conn(":memory:")


def test_dim_date_ends_one_year_after_run_date():
    dw = _dw()
    dw_load.load_dim_date(dw, _DAY)
    end = dw.execute("SELECT MAX(date_key) FROM dim_date").fetchone()[0]
    assert pd.Timestamp(end) == pd.Timestamp("2027-12-08")


def test_dim_date_handles_29_february():
    dw = _dw()
    dw_load.load_dim_date(dw, "2028-02-29")
    end = dw.execute("SELECT MAX(date_key) FROM dim_date").fetchone()[0]
    assert pd.Timestamp(end) == pd.Timestamp("2029-02-28")


def test_dim_member_age_band_uses_run_date():
    members = pd.DataFrame(
        {
            "member_id": [1],
            "person_id": ["M1"],
            "dob": pd.to_datetime(["1996-12-09"]),
            "gender": ["F"],
            "region": ["East"],
        }
    )

    def band_on(run_date: str) -> str:
        dw = _dw()
        with patch("src.dw_load.pd.read_sql", return_value=members.copy()):
            dw_load.load_dim_member(dw, MagicMock(), run_date)
        return dw.execute("SELECT age_band FROM dim_member").fetchone()[0]

    assert band_on("2026-12-08") == "19-30"
    assert band_on("2027-12-10") == "31-45"
