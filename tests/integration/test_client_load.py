"""Load each client's sample file through its real YAML config, then check every stage.

Uses its own temporary database, so the claims already loaded for other tests
(or for local work) are left alone.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from sqlalchemy import text

from src.dw_load import run_dw_load
from src.load import load_from_client_csv
from src.source_data import read_amount_name
from src.transform import run_transform
from src.utils import get_engine

_REPO = Path(__file__).resolve().parents[2]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("client", "amount", "paid_total", "first_claim"),
    [
        (
            "client_a",
            "charge amt",
            45450.0,
            (1001, "2023-01-10", "E11.9", "99213", 1200.0, "M", "Northeast"),
        ),
        (
            "client_b",
            "paid usd",
            39550.0,
            (2001, "2023-01-12", "E11.9", "99213", 950.0, "M", "Northeast"),
        ),
        (
            "client_c",
            "reimbursed amount",
            41900.0,
            (1, "2009-01-05", "4019", "9904", 80.0, "Male", "CA"),
        ),
    ],
)
def test_client_file_reaches_every_stage(
    client, amount, paid_total, first_claim, empty_database, tmp_path, monkeypatch
):
    source = tmp_path / "data" / "clients" / client / "claims.csv"
    source.parent.mkdir(parents=True)
    shutil.copy(_REPO / "tests" / "fixtures" / "clients" / f"{client}.csv", source)
    config = _REPO / "config" / "clients" / f"{client}.yaml"
    monkeypatch.chdir(tmp_path)  # the config's file path is relative to the project folder

    load_from_client_csv(str(config))
    out = str(tmp_path / "out")
    run_transform(output_dir=out)
    run_dw_load(str(tmp_path / "dw.duckdb"), report_dir=out, output_dir=out)

    with get_engine().connect() as con:
        loaded = con.execute(
            text("SELECT COUNT(*), SUM(paid_amount)::float FROM insurance.claim")
        ).one()
        counts = con.execute(
            text(
                "SELECT (SELECT COUNT(*) FROM insurance.member),"
                " (SELECT COUNT(*) FROM insurance.provider)"
            )
        ).one()
        # Each client names these columns differently, so this row proves the column map.
        row = con.execute(
            text(
                "SELECT c.member_id, c.service_date::text, c.diagnosis_code, c.procedure_code,"
                " c.paid_amount::float, m.gender, m.region"
                " FROM insurance.claim c JOIN insurance.member m USING (member_id)"
                " ORDER BY c.service_date LIMIT 1"
            )
        ).one()
    assert tuple(loaded) == (20, paid_total)
    assert tuple(counts) == (10, 5)
    assert tuple(row) == first_claim

    for name in (
        "kpis",
        "monthly",
        "paid_to_billed",
        "network_summary",
        "diagnosis_summary",
        "provider_summary",
    ):
        df = pd.read_csv(f"{out}/{name}.csv")
        assert (df["claims"].sum(), df["paid_total"].sum()) == (20, paid_total), name
    assert read_amount_name(out) == amount
    with duckdb.connect(str(tmp_path / "dw.duckdb"), read_only=True) as dw:
        fact = dw.execute("SELECT COUNT(*), SUM(paid_amount) FROM fact_claims").fetchone()
        # Every claim keeps the ID it had in the client's file.
        traced = dw.execute(
            "SELECT COUNT(DISTINCT f.source_claim_id), MIN(f.source_claim_id),"
            " COUNT(m.person_id), COUNT(p.source_id)"
            " FROM fact_claims f JOIN dim_member m USING (member_id)"
            " JOIN dim_provider p USING (provider_id)"
        ).fetchone()
    assert fact == (20, paid_total)
    assert traced == (20, f"{client[-1].upper()}001", 20, 20)
