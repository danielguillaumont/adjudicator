"""Shared fixtures. Every test gets an isolated in-memory SQLite database."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

# Never let a developer's .env point tests at a real database.
os.environ["ADJ_DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import StaticPool

from adjudicator import database
from adjudicator.config import get_settings


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("ADJ_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    yield tmp_path / "data"
    get_settings.cache_clear()


@pytest.fixture
def engine(data_dir: Path) -> Iterator[Engine]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    database._enable_sqlite_foreign_keys(engine)
    database.Base.metadata.create_all(engine)
    database.configure(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    from adjudicator.main import create_app

    # A loopback Host (the API refuses others) and the client header writes need.
    with TestClient(
        create_app(), base_url="http://127.0.0.1", headers={"X-Adjudicator-Client": "tests"}
    ) as test_client:
        yield test_client
