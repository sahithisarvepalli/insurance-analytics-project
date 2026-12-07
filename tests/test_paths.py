"""Tests for src.paths.safe_path, the guard on file paths given on the command line."""

from __future__ import annotations

import pytest

from src.paths import safe_path


def test_safe_path_allows_paths_inside_base(tmp_path):
    assert safe_path("outputs/client_a", base=str(tmp_path)) == str(
        tmp_path / "outputs" / "client_a"
    )
    assert safe_path(".", base=str(tmp_path)) == str(tmp_path)
    assert safe_path("outputs/report.xlsx", base=str(tmp_path)) == str(
        tmp_path / "outputs" / "report.xlsx"
    )


@pytest.mark.parametrize("bad", ["..", "../other", "outputs/../../x", "/etc"])
def test_safe_path_rejects_paths_outside_base(tmp_path, bad):
    with pytest.raises(ValueError, match="inside"):
        safe_path(bad, base=str(tmp_path))


def test_safe_path_defaults_to_current_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert safe_path("outputs") == str(tmp_path / "outputs")
    with pytest.raises(ValueError, match="inside"):
        safe_path("../elsewhere")
