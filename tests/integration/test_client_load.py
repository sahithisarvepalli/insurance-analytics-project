"""Load each client's sample file through its real YAML config, then check every stage.

Uses its own temporary database, so the claims already loaded for other tests
(or for local work) are left alone.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from src.dw_load import run_dw_load
from src.load import load_from_client_csv
from src.transform import run_transform
from src.utils import get_engine

_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def empty_database(monkeypatch):
    """Point DATABASE_URL at a new, empty database and drop it afterwards."""
    name = f"test_{uuid.uuid4().hex}"
    server = get_engine()
    admin = create_engine(server.url, isolation_level="AUTOCOMMIT")
    with admin.connect() as con:
        con.execute(text(f"CREATE DATABASE {name}"))
    url = server.url.set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    try:
        yield
    finally:
        with admin.connect() as con:
            con.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("client", "paid_total", "first_claim"),
    [
        (
            "client_a",
            45450.0,
            (1001, "2023-01-10", "E11.9", "99213", 1200.0, "M", "Northeast"),
        ),
        (
            "client_b",
            39550.0,
            (2001, "2023-01-12", "E11.9", "99213", 950.0, "M", "Northeast"),
        ),
    ],
)
def test_client_file_reaches_every_stage(
    client, paid_total, first_claim, empty_database, tmp_path, monkeypatch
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

    for name in ("kpis", "monthly", "loss_ratio", "network_summary", "diagnosis_summary"):
        df = pd.read_csv(f"{out}/{name}.csv")
        assert (df["claims"].sum(), df["paid_total"].sum()) == (20, paid_total), name
    with duckdb.connect(str(tmp_path / "dw.duckdb"), read_only=True) as dw:
        fact = dw.execute("SELECT COUNT(*), SUM(paid_amount) FROM fact_claims").fetchone()
    assert fact == (20, paid_total)
