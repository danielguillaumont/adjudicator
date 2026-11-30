"""Migrations go up and down cleanly and match the models, on SQLite and PostgreSQL.

PostgreSQL tests run when ``ADJ_TEST_POSTGRES_URL`` points at a disposable
database (CI provides one). They are skipped otherwise, with that reason.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import DatabaseError

from adjudicator import models  # noqa: F401  (registers tables)
from adjudicator.database import Base

API_DIR = Path(__file__).resolve().parents[1]
POSTGRES_URL = os.environ.get("ADJ_TEST_POSTGRES_URL", "")


def _config(connection: object) -> Config:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def _round_trip(engine: Engine) -> None:
    with engine.begin() as connection:
        command.upgrade(_config(connection), "head")
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == [], f"Models and migrations differ: {diff}"
        tables = set(inspect(connection).get_table_names())
        assert set(Base.metadata.tables) <= tables
    with engine.begin() as connection:
        command.downgrade(_config(connection), "base")
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) <= {"alembic_version"}
    with engine.begin() as connection:
        command.upgrade(_config(connection), "head")
    _assert_append_only(engine)


def _assert_append_only(engine: Engine) -> None:
    """After migrating, the database itself refuses to change or remove ledger rows."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO ledger_entries (seq, entry_type, actor, payload, payload_sha256, "
                "prev_hash, entry_hash, signature, created_at) VALUES (1, 'tenant.created', "
                "'migration test', '{}', :h, :prev, :h, :sig, CURRENT_TIMESTAMP)"
            ),
            {"h": "a" * 64, "prev": "0" * 64, "sig": "b" * 128},
        )
    statements = [
        "UPDATE ledger_entries SET actor = 'x'",
        "DELETE FROM ledger_entries",
    ]
    if engine.dialect.name == "postgresql":
        statements.append("TRUNCATE ledger_entries")
    for statement in statements:
        with engine.connect() as connection, pytest.raises(DatabaseError, match="append-only"):
            connection.execute(text(statement))
    with engine.connect() as connection:
        assert connection.execute(text("SELECT actor FROM ledger_entries")).scalar_one() == (
            "migration test"
        )


def test_sqlite_upgrade_downgrade_upgrade(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'm.db').as_posix()}")
    try:
        _round_trip(engine)
    finally:
        engine.dispose()


@pytest.fixture
def postgres_engine() -> Iterator[Engine]:
    if not POSTGRES_URL:
        pytest.skip(
            "Set ADJ_TEST_POSTGRES_URL to a disposable PostgreSQL database to run this test."
        )
    admin = create_engine(POSTGRES_URL, isolation_level="AUTOCOMMIT")
    schema = f"mig_{uuid.uuid4().hex[:10]}"
    with admin.connect() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(POSTGRES_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.mark.postgres
def test_postgres_upgrade_downgrade_upgrade(postgres_engine: Engine) -> None:
    _round_trip(postgres_engine)
