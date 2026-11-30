"""Ingest tokens: shown once, hashed, one tenant, runs:write only, revocable, ledgered."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_imports import _story_path

from adjudicator.auth_store import set_owner_password
from adjudicator.config import get_settings
from adjudicator.models import CollectionRun, IngestToken, LedgerEntry, Tenant


def _harbourline(engine: Engine) -> Tenant:
    """The fictional tenant, created by importing its first Maester run."""
    from adjudicator.importer import import_run

    with Session(engine, expire_on_commit=False) as session:
        outcome = import_run(
            session,
            tool="maester",
            data=_story_path("maester", 31).read_bytes(),
            data_dir=get_settings().data_dir,
        )
        tenant = outcome.run.tenant
        session.expunge(tenant)
        return tenant


def _other_tenant(engine: Engine) -> Tenant:
    with Session(engine, expire_on_commit=False) as session:
        tenant = Tenant(
            display_name="Northwind Clinic (fictional)",
            primary_domain="northwind.example",
            tenant_guid="00000000-0000-4000-8000-00000000c0de",
        )
        session.add(tenant)
        session.commit()
        session.expunge(tenant)
        return tenant


def _create(client: TestClient, tenant: Tenant, name: str = "Nightly collector") -> Any:
    response = client.post(f"/api/collection/tokens?tenantId={tenant.id}", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _ingest(client: TestClient, token: str | None, day: int = 52, tool: str = "maester") -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    path = _story_path(tool, day)
    return client.post(
        "/api/ingest/runs",
        data={"tool": tool},
        files={"file": (path.name, path.read_bytes(), "application/json")},
        headers=headers,
    )


def test_a_token_is_shown_once_and_stored_only_as_a_hash(
    client: TestClient, engine: Engine
) -> None:
    tenant = _harbourline(engine)
    created = _create(client, tenant)
    token = created["token"]
    assert token.startswith("adj_ingest_")
    assert created["ingestToken"]["scope"] == "runs:write"
    listed = client.get(f"/api/collection/tokens?tenantId={tenant.id}").json()
    assert token not in json.dumps(listed)
    assert [t["name"] for t in listed["tokens"]] == ["Nightly collector"]
    with Session(engine) as session:
        row = session.scalars(select(IngestToken)).one()
        secret = token.rsplit("_", 1)[1]
        assert row.secret_hash.startswith("$argon2id$") and secret not in row.secret_hash
        entry = session.scalars(
            select(LedgerEntry).where(LedgerEntry.entry_type == "ingest_token.created")
        ).one()
        assert entry.tenant_id == tenant.id and secret not in json.dumps(entry.payload)


def test_a_collector_uploads_into_the_tokens_tenant(client: TestClient, engine: Engine) -> None:
    tenant = _harbourline(engine)
    token = _create(client, tenant)["token"]
    response = _ingest(client, token)
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"created", "runId", "message"}  # nothing to read back
    assert _ingest(client, token).status_code == 200  # the same file again: no duplicate
    with Session(engine) as session:
        run = session.get(CollectionRun, uuid.UUID(body["runId"]))
        assert run is not None and run.tenant_id == tenant.id
        imported = session.scalars(
            select(LedgerEntry).where(LedgerEntry.entry_type == "run.imported")
        ).all()
        assert imported[-1].actor == "collector with ingest token 'Nightly collector'"
        assert session.scalars(select(IngestToken)).one().last_used_at is not None


def test_a_file_from_another_tenant_is_refused(client: TestClient, engine: Engine) -> None:
    _harbourline(engine)
    other = _other_tenant(engine)
    token = _create(client, other)["token"]
    response = _ingest(client, token)
    assert response.status_code == 409
    assert "Northwind Clinic (fictional)" in response.json()["detail"]


@pytest.mark.parametrize(
    "token",
    [None, "adj_ingest_000000000000_" + "A" * 43, "not-a-token"],
    ids=["missing", "unknown", "malformed"],
)
def test_without_a_valid_token_nothing_is_imported(
    client: TestClient, engine: Engine, token: str | None
) -> None:
    _harbourline(engine)
    response = _ingest(client, token)
    assert response.status_code == 401
    assert "Authorization: Bearer" in response.json()["detail"]
    with Session(engine) as session:
        assert len(session.scalars(select(CollectionRun)).all()) == 1


def test_a_revoked_token_stops_working_and_the_revocation_is_ledgered(
    client: TestClient, engine: Engine
) -> None:
    tenant = _harbourline(engine)
    created = _create(client, tenant)
    token_id = created["ingestToken"]["id"]
    revoked = client.post(f"/api/collection/tokens/{token_id}/revoke?tenantId={tenant.id}")
    assert revoked.status_code == 200 and revoked.json()["revokedAt"]
    assert _ingest(client, created["token"]).status_code == 401
    with Session(engine) as session:
        types = [e.entry_type for e in session.scalars(select(LedgerEntry))]
        assert types.count("ingest_token.revoked") == 1


def test_a_token_for_one_tenant_cant_be_revoked_through_another(
    client: TestClient, engine: Engine
) -> None:
    tenant = _harbourline(engine)
    other = _other_tenant(engine)
    token_id = _create(client, tenant)["ingestToken"]["id"]
    response = client.post(f"/api/collection/tokens/{token_id}/revoke?tenantId={other.id}")
    assert response.status_code == 404


READS = [
    "/api/runs",
    "/api/tenants",
    "/api/ledger",
    "/api/overview",
    "/api/access/campaigns",
    "/api/identity/snapshots",
    "/api/collection/tokens",
    "/api/alerts",
]


def test_an_ingest_token_cant_read_anything(client: TestClient, engine: Engine) -> None:
    tenant = _harbourline(engine)
    token = _create(client, tenant)["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    for path in READS:
        response = client.get(path, headers=bearer)
        assert response.status_code == 403, path
        assert "can only upload runs" in response.json()["detail"]
    write = client.post(
        f"/api/collection/tokens?tenantId={tenant.id}", json={"name": "x"}, headers=bearer
    )
    assert write.status_code == 403


@pytest.fixture
def secured(
    engine: Engine, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("ADJ_REQUIRE_LOGIN", "1")
    get_settings.cache_clear()
    with Session(engine) as session:
        set_owner_password(
            session,
            username="owner",
            password="a long fictional pass",
            data_dir=data_dir,
            actor="t",
        )
    from adjudicator.main import create_app

    with TestClient(
        create_app(), base_url="https://127.0.0.1", headers={"X-Adjudicator-Client": "collector"}
    ) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_with_login_on_a_collector_still_uploads_but_reads_nothing(
    secured: TestClient, engine: Engine
) -> None:
    tenant = _harbourline(engine)
    with Session(engine) as session:
        from adjudicator.auth_store import create_ingest_token

        token = create_ingest_token(
            session,
            session.get(Tenant, tenant.id),
            name="GitHub Actions",  # type: ignore[arg-type]
            data_dir=get_settings().data_dir,
            actor="t",
        ).token
    assert _ingest(secured, token).status_code == 201
    for path in READS:
        assert secured.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 403
        assert secured.get(path).status_code == 401
