"""Tests that small groups never reach a published chart or table."""

from __future__ import annotations

import pandas as pd
import pytest

from src.generate_html_report import (
    _diagnosis_content,
    _kpis_content,
    _monthly_content,
    _network_content,
    _paid_to_billed_content,
)
from src.privacy import publishable, suppress_small_groups


def _regions(claims: dict[str, int]) -> pd.DataFrame:
    return pd.DataFrame({"member_region": list(claims), "claims": list(claims.values())})


@pytest.mark.parametrize(
    ("claims", "visible"),
    [
        ({"A": 11, "B": 50}, ["A", "B"]),
        ({"A": 10, "B": 5, "C": 50}, ["C"]),
        # Hiding only A would give it away as the total minus B and C.
        ({"A": 10, "B": 20, "C": 50}, ["C"]),
        ({"A": 1, "B": 50}, []),
    ],
)
def test_small_groups_are_hidden(claims, visible):
    shown = suppress_small_groups(_regions(claims), ["member_region"])
    assert shown["member_region"].tolist() == visible


def test_inner_groups_are_checked_within_their_outer_group():
    df = pd.DataFrame(
        {
            "member_region": ["A", "A", "B", "B"],
            "in_network": [True, False, True, False],
            "claims": [40, 3, 30, 20],
        }
    )
    shown = suppress_small_groups(df, ["member_region", "in_network"])
    # A's 40 goes too: A's total of 43 minus 40 would reveal the group of 3.
    assert shown["claims"].tolist() == [30, 20]


def test_a_group_with_few_members_is_hidden_with_a_partner():
    """One member with 40 claims is hidden, and so is the next smallest group.

    Dropping only that member would leave its total as the published total minus the rest.
    """
    df = pd.DataFrame(
        {
            "provider": ["P-ONE", "P-MID", "P-BIG"],
            "claims": [40, 200, 300],
            "members": [1, 150, 160],
            "paid_total": [90000.0, 50000.0, 60000.0],
        }
    )
    shown = publishable(df, "provider")
    assert shown["provider"].tolist() == ["P-BIG"]
    assert list(shown.columns) == list(df.columns)


def test_overlapping_groups_drop_only_the_small_ones():
    """A member counts under each condition, so the conditions never add up to a total."""
    df = pd.DataFrame(
        {
            "condition": ["Rare", "Common", "Usual"],
            "claims": [40, 200, 300],
            "members": [1, 15, 160],
        }
    )
    shown = publishable(df, "condition", overlapping=True)
    assert shown["condition"].tolist() == ["Common", "Usual"]


def _monthly(claims: list[int]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "month": ["2023-11-01", "2023-11-01", "2023-12-01", "2023-12-01"],
            "member_region": ["Big Hospital", "Small Hospital"] * 2,
            "in_network": True,
            "claims": claims,
            "paid_total": [9000.0, 8330.81, 9500.0, 8100.0],
        }
    )


def test_monthly_combines_regions_when_a_point_is_too_small():
    html = _monthly_content(_monthly([40, 1, 40, 30]))
    assert "All regions" in html
    assert "Small Hospital" not in html
    assert "8330.81" not in html


def test_monthly_keeps_regions_when_every_point_is_large_enough():
    html = _monthly_content(_monthly([40, 11, 40, 30]))
    assert "Small Hospital" in html
    assert "All regions" not in html


def _group_table(column: str) -> pd.DataFrame:
    return pd.DataFrame(
        {
            column: ["BIG1", "BIG2", "TINY1", "TINY2"],
            "claims": [40, 30, 6, 5],
            "in_network": True,
            "paid_total": [900.0, 800.0, 7777.0, 6666.0],
            "billed_total": 0.0,
            "allowed_total": 0.0,
        }
    )


@pytest.mark.parametrize(
    ("content", "column"),
    [
        (_kpis_content, "member_region"),
        (_paid_to_billed_content, "member_region"),
        (_diagnosis_content, "diagnosis_code"),
    ],
)
def test_charts_leave_out_small_groups(content, column):
    html = content(_group_table(column))
    assert "BIG1" in html
    assert "TINY1" not in html
    assert "Groups with fewer than 11 claims are not shown" in html


def test_network_chart_hides_both_sides_of_a_small_split():
    df = pd.DataFrame(
        {
            "in_network": [True, False],
            "claims": [97, 3],
            "paid_total": [9000.0, 300.0],
            "utilization_pct": [97.0, 3.0],
        }
    )
    html = _network_content(df)
    assert "too small to publish" in html
    assert "97.0" not in html
