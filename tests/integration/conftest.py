"""Fixtures shared by the integration tests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text

from src.utils import get_engine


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
