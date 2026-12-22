"""Unit tests for the data-shaping helpers in src.load (no database needed)."""

from __future__ import annotations

import pandas as pd
import pytest

from src.load import _check_code_widths, _map_to_surrogate, _truncate_descriptive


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


def test_check_code_widths_rejects_long_codes():
    frames = {"claims": pd.DataFrame({"diagnosis_code": ["A01", "TOOLONGCODE"]})}
    with pytest.raises(ValueError, match="diagnosis_code' in claims"):
        _check_code_widths(frames)


def test_check_code_widths_allows_short_codes_and_nulls():
    frames = {"claims": pd.DataFrame({"procedure_code": ["99213", None]})}
    _check_code_widths(frames)


def test_truncate_descriptive_trims_in_place_and_keeps_nulls():
    members = pd.DataFrame({"gender": ["F" * 15, None], "region": ["North", "South"]})
    claims = pd.DataFrame({"place_of_service": ["X" * 30]})
    _truncate_descriptive({"members": members, "claims": claims})
    assert members["gender"].iloc[0] == "F" * 10
    assert pd.isna(members["gender"].iloc[1])
    assert claims["place_of_service"].iloc[0] == "X" * 20
