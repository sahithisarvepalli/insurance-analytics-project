"""Every pipeline command refuses file paths outside the project folder.

Each check runs before any database connection, so these tests need no Postgres.
"""

from __future__ import annotations

import argparse
from unittest.mock import patch

import pytest

from src import dw_load, generate_html_report, load, model, report, transform


@pytest.fixture(autouse=True)
def _run_in_tmp(tmp_path, monkeypatch):
    """Treat a fresh temp folder as the project folder."""
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize(
    ("entry", "argv"),
    [
        (transform.main, ["--output-dir", "../outside"]),
        (model.main, ["--output-dir", "../outside"]),
        (dw_load.main, ["--dw-path", "../outside/dw.duckdb"]),
        (dw_load.main, ["--report-dir", "/etc"]),
        (dw_load.main, ["--output-dir", "outputs/../../x"]),
        (report.cli, ["--output-dir", "../outside"]),
        (report.cli, ["--out", "../outside/report.xlsx"]),
        (generate_html_report.cli, ["--output-dir", "../outside"]),
        (generate_html_report.cli, ["--out", "/tmp/elsewhere/dashboard.html"]),
    ],
)
def test_cli_rejects_paths_outside_project(entry, argv):
    with patch("src.utils.create_engine") as engine:
        with pytest.raises(ValueError, match="inside"):
            entry(argv)
    engine.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        argparse.Namespace(
            client_config="../client.yaml", kaggle_config=None, kaggle_dataset=None, run_date=None
        ),
        argparse.Namespace(
            client_config=None,
            kaggle_config="/etc/kaggle.yaml",
            kaggle_dataset=None,
            run_date=None,
        ),
    ],
)
def test_load_rejects_config_outside_project(args):
    with pytest.raises(ValueError, match="inside"):
        load.main(args)


def test_transform_main_passes_absolute_path_inside_project(tmp_path):
    with patch("src.transform.run_transform") as run:
        transform.main(["--output-dir", "outputs/client_a"])
    run.assert_called_once_with(output_dir=str(tmp_path / "outputs" / "client_a"), run_date=None)


def test_model_main_passes_absolute_path_inside_project(tmp_path):
    with patch("src.model.run_model") as run:
        model.main(["--output-dir", "outputs/client_a"])
    run.assert_called_once_with(output_dir=str(tmp_path / "outputs" / "client_a"), run_date=None)


def test_dw_load_main_uses_defaults_inside_project(tmp_path, monkeypatch):
    monkeypatch.delenv("DW_PATH", raising=False)
    with patch("src.dw_load.run_dw_load") as run:
        dw_load.main([])
    run.assert_called_once_with(
        str(tmp_path / "outputs" / "insurance_dw.duckdb"),
        report_dir=str(tmp_path / "build" / "reports"),
        output_dir=str(tmp_path / "outputs"),
        run_date=None,
    )


def test_load_main_passes_client_config_inside_project(tmp_path):
    args = argparse.Namespace(
        client_config="config/clients/acme.yaml",
        kaggle_config=None,
        kaggle_dataset=None,
        run_date=None,
    )
    with patch("src.load.load_from_client_csv") as run:
        load.main(args)
    run.assert_called_once_with(str(tmp_path / "config" / "clients" / "acme.yaml"), None)


def test_report_cli_writes_workbook_inside_project(tmp_path):
    report.cli(["--output-dir", "outputs/client_a"])
    assert (tmp_path / "outputs" / "client_a" / "insurance_summary.xlsx").exists()
