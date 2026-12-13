"""Run separation-of-duties rules against a recorded fictional tenant (``adj sod test``).

The fixture's recorded Graph responses are replayed through the real collector into
a throwaway in-memory database, so a rule is tested exactly as it would run on a
snapshot. Nothing touches the configured database or any tenant.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from adjudicator import database
from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import load_recording, replay_transport
from adjudicator.identity_collect import collect, fixed_clock
from adjudicator.identity_store import store_snapshot
from adjudicator.models import Tenant
from adjudicator.redaction import token
from adjudicator.sod import Match, Rule
from adjudicator.sod_store import snapshot_matches

FIXTURE_TIME = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)


def fixture_matches(
    fixture_dir: Path, rules: Sequence[Rule]
) -> tuple[list[Match], Callable[[str], frozenset[str]]]:
    story = json.loads((fixture_dir / "story.json").read_text(encoding="utf-8"))
    recording = load_recording(fixture_dir / "snapshot.json")
    with GraphClient(
        lambda: "fixture", transport=replay_transport(recording), sleep=lambda _s: None
    ) as client:
        raw = collect(
            client, tenant_guid=story["tenant"]["tenantGuid"], clock=fixed_clock(FIXTURE_TIME)
        )
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    database._enable_sqlite_foreign_keys(engine)
    database.Base.metadata.create_all(engine)
    try:
        with tempfile.TemporaryDirectory() as scratch, Session(engine) as session:
            tenant = Tenant(
                display_name=story["tenant"]["displayName"],
                primary_domain=story["tenant"]["primaryDomain"],
                tenant_guid=story["tenant"]["tenantGuid"],
            )
            session.add(tenant)
            session.commit()
            outcome = store_snapshot(
                session, tenant=tenant, raw=raw, data_dir=Path(scratch), actor="sod-test"
            )
            salt = tenant.redaction_salt
            matches = snapshot_matches(session, outcome.snapshot, salt, list(rules))
    finally:
        engine.dispose()

    def resolve(name: str) -> frozenset[str]:
        return frozenset({name, token("name", name, salt)})

    return matches, resolve
