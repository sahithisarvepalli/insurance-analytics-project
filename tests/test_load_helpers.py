"""Unit tests for the data-shaping helpers in src.load (no database needed)."""

from __future__ import annotations

import pandas as pd
import pytest

from src.load import _check_widths, _map_to_surrogate


def test_map_to_surrogate_leaves_integer_keys_alone():
    dim = pd.DataFrame({"provider_id": [1, 2]})
    fk = pd.DataFrame({"provider_id": [2, 1, 2]})
    new_dim, new_fk = _map_to_surrogate(dim, "provider_id", fk)
    assert new_dim is dim
    assert new_fk is fk


def test_map_to_surrogate_keeps_numeric_strings():
    dim = pd.DataFrame({"member_id": ["1001", "1002"]})
    fk = pd.DataFrame({"member_id": ["1002", "1001"]})
    new_dim, new_fk = _map_to_surrogate(dim, "member_id", fk)
    assert new_dim["member_id"].tolist() == [1001, 1002]
    assert new_fk["member_id"].tolist() == [1002, 1001]


@pytest.mark.parametrize("bad", ["M9", "1003"])
def test_map_to_surrogate_names_a_claim_key_missing_from_numeric_members(bad):
    """Numeric member IDs once turned a claim's "M9" into an empty key without a word."""
    dim = pd.DataFrame({"member_id": ["1001", "1002"]})
    fk = pd.DataFrame({"member_id": ["1001", bad]})
    with pytest.raises(ValueError, match=f"'member_id'.*'{bad}'"):
        _map_to_surrogate(dim, "member_id", fk)


def test_map_to_surrogate_keeps_ids_with_leading_zeros_apart():
    dim = pd.DataFrame({"member_id": ["007", "7"]})
    fk = pd.DataFrame({"member_id": ["7", "007"]})
    new_dim, new_fk = _map_to_surrogate(dim, "member_id", fk)
    assert new_dim["member_id"].tolist() == [1, 2]
    assert new_fk["member_id"].tolist() == [2, 1]


def test_map_to_surrogate_numbers_string_ids_consistently():
    dim = pd.DataFrame({"provider_id": ["P01", "P02", None]})
    fk = pd.DataFrame({"provider_id": ["P02", "P01", None]})
    new_dim, new_fk = _map_to_surrogate(dim, "provider_id", fk)
    assert new_dim["provider_id"].tolist()[:2] == [1, 2]
    assert pd.isna(new_dim["provider_id"].iloc[2])
    assert new_fk["provider_id"].tolist()[:2] == [2, 1]
    assert pd.isna(new_fk["provider_id"].iloc[2])


def test_map_to_surrogate_raises_on_unknown_foreign_key():
    dim = pd.DataFrame({"provider_id": ["P01"]})
    fk = pd.DataFrame({"provider_id": ["P01", "P99"]})
    with pytest.raises(ValueError, match="'P99'"):
        _map_to_surrogate(dim, "provider_id", fk)


def test_map_to_surrogate_lists_at_most_five_unknown_keys():
    dim = pd.DataFrame({"provider_id": ["P01"]})
    fk = pd.DataFrame({"provider_id": [f"X{i}" for i in range(8)]})
    with pytest.raises(ValueError, match=r"\(and 3 more\)"):
        _map_to_surrogate(dim, "provider_id", fk)


def test_map_to_surrogate_skips_when_key_missing():
    dim = pd.DataFrame({"other": [1]})
    fk = pd.DataFrame({"provider_id": ["P01"]})
    assert _map_to_surrogate(dim, "provider_id", fk) == (dim, fk)


@pytest.mark.parametrize(
    ("column", "width"), [("diagnosis_code", 8), ("region", 50), ("person_id", 50)]
)
def test_value_wider_than_its_column_is_refused_not_cut(column, width):
    fits = pd.DataFrame({column: ["x" * width, None]})
    _check_widths({"members": fits})
    too_long = {"members": pd.DataFrame({column: ["x" * (width + 1), None]})}
    with pytest.raises(ValueError, match=f"'{column}' in members has 1 value"):
        _check_widths(too_long)
