"""Shared fixtures. Every test gets an isolated in-memory SQLite database."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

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


# -------------------------------------------------- a review completed on day 45


@pytest.fixture
def day45_review(engine: Engine, data_dir: Path) -> tuple[Any, Any]:
    """Snapshots for days 1 and 45 only; a review revokes the disabled Global
    Administrator and the referrals guest who leaves on day 75."""
    from datetime import UTC, datetime

    from sqlalchemy.orm import Session
    from test_identity import generator, raw_snapshot

    from adjudicator import demo
    from adjudicator.access_review import GLOBAL_ADMIN_KEY, Scope
    from adjudicator.campaigns import complete, create_campaign, decide
    from adjudicator.catalogs import load_bundle
    from adjudicator.frameworks import sync_catalogs
    from adjudicator.identity_store import store_snapshot

    completed = datetime(2026, 10, 20, 16, tzinfo=UTC)
    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    tenant = demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
    for day in (1, 45):
        store_snapshot(session, tenant=tenant, raw=raw_snapshot(day), data_dir=data_dir, actor="t")
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Autumn access review",
        scope=Scope(frozenset({"privileged_roles", "guests"}), frozenset()),
        reviewers=None,
        due_at=datetime(2026, 10, 31, tzinfo=UTC),
        actor="tests",
        data_dir=data_dir,
        now=datetime(2026, 10, 15, 9, tzinfo=UTC),
    )
    ids = generator()
    former, leaving = ids.oid("user:former-it"), ids.oid("guest:ortho-4")
    revoke = [
        i.id
        for i in campaign.items
        if (i.principal_object_id == former and i.resource_key == GLOBAL_ADMIN_KEY)
        or (i.principal_object_id == leaving and i.resource_name == "Partner - referrals")
    ]
    assert len(revoke) == 2

    def say(item_ids: list[Any], decision: str, why: str | None) -> None:
        decide(
            session,
            tenant=tenant,
            campaign=campaign,
            item_ids=item_ids,
            decision=decision,
            justification=why,
            actor="IT lead",
            data_dir=data_dir,
            now=datetime(2026, 10, 16, 10, tzinfo=UTC),
        )

    say(revoke, "revoke", "Not needed any more.")
    say([i.id for i in campaign.items if i.decision is None and i.privileged], "keep", "Needed.")
    say([i.id for i in campaign.items if i.decision is None], "keep", None)
    complete(
        session, tenant=tenant, campaign=campaign, actor="tests", data_dir=data_dir, now=completed
    )
    return session, campaign
