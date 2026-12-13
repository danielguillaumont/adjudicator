"""Workload identities (v4 M1): named, explained risk for every service principal."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import load_recording, replay_transport
from adjudicator.identity_collect import collect, fixed_clock
from adjudicator.identity_store import store_snapshot
from adjudicator.models import Tenant
from adjudicator.workload import (
    TIER0_APP_PERMISSIONS,
    Credential,
    WorkloadInput,
    assess,
    assess_all,
)
from adjudicator.workload_store import assess_snapshot

ROOT = Path(__file__).resolve().parents[3]
PEMBERTON = ROOT / "fixtures/pemberton-identity"
AT = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)


def _item(**kw: object) -> WorkloadInput:
    base: dict[str, object] = {
        "key": "app-1",
        "label": "App",
        "registered_here": True,
        "home_tenant": True,
        "enabled": True,
        "owners": 1,
    }
    base.update(kw)
    return WorkloadInput(**base)  # type: ignore[arg-type]


def _codes(item: WorkloadInput) -> set[str]:
    return {f.code for f in assess(item, AT).findings}


@pytest.mark.parametrize("permission", sorted(TIER0_APP_PERMISSIONS))
def test_tier0_permissions_are_critical(permission: str) -> None:
    result = assess(_item(graph_app_permissions=[permission]), AT)
    assert result.level == "critical" and result.tier == "tier0"
    assert permission in result.findings[0].message


def test_directory_readwrite_all_is_high_not_tier0() -> None:
    result = assess(_item(graph_app_permissions=["Directory.ReadWrite.All"]), AT)
    assert result.level == "high" and result.tier == "high"


def test_ownerless_and_foreign_powerful_apps() -> None:
    assert assess(_item(owners=0, graph_app_permissions=["User.Read.All"]), AT).level == "medium"
    assert assess(_item(owners=0, graph_app_permissions=["Mail.Send"]), AT).level == "high"
    foreign = _item(
        registered_here=False, home_tenant=False, owners=0, graph_app_permissions=["Mail.ReadWrite"]
    )
    assert "foreign-powerful" in _codes(foreign) and "no-owner" not in _codes(foreign)


def test_credentials() -> None:
    secret = Credential("secret", AT - timedelta(days=900), AT + timedelta(days=200))
    assert {"secret", "long-lived"} <= _codes(_item(credentials=[secret]))
    cert = Credential("certificate", AT - timedelta(days=100), AT + timedelta(days=10))
    assert _codes(_item(credentials=[cert])) == {"expiring"}
    gone = Credential("secret", AT - timedelta(days=400), AT - timedelta(days=5))
    result = assess(_item(credentials=[gone], graph_app_permissions=["User.Read.All"]), AT)
    assert "only-expired" in {f.code for f in result.findings} and result.level == "low"
    unknown_start = Credential("secret", None, AT + timedelta(days=3000))
    assert "long-lived" not in _codes(_item(credentials=[unknown_start]))


def test_nothing_granted_is_none_and_order_is_riskiest_first() -> None:
    quiet = _item(key="q", label="Quiet")
    assert assess(quiet, AT).level == "none" and assess(quiet, AT).tier == "none"
    ranked = assess_all(
        [
            quiet,
            _item(
                key="t", label="Tier0", graph_app_permissions=["RoleManagement.ReadWrite.Directory"]
            ),
        ],
        AT,
    )
    assert [a.key for a in ranked] == ["t", "q"]


def _pemberton(engine: Engine, data_dir: Path) -> tuple[Session, object, Tenant]:
    story = json.loads((PEMBERTON / "story.json").read_text(encoding="utf-8"))
    recording = load_recording(PEMBERTON / "snapshot.json")
    with GraphClient(
        lambda: "x", transport=replay_transport(recording), sleep=lambda _s: None
    ) as client:
        raw = collect(client, tenant_guid=story["tenant"]["tenantGuid"], clock=fixed_clock(AT))
    session = Session(engine)
    tenant = Tenant(
        display_name=story["tenant"]["displayName"],
        primary_domain=story["tenant"]["primaryDomain"],
        tenant_guid=story["tenant"]["tenantGuid"],
    )
    session.add(tenant)
    session.commit()
    outcome = store_snapshot(session, tenant=tenant, raw=raw, data_dir=data_dir, actor="tests")
    return session, outcome.snapshot, tenant


def test_pemberton_planted_apps(engine: Engine, data_dir: Path) -> None:
    session, snapshot, tenant = _pemberton(engine, data_dir)
    results = {a.label: a for a in assess_snapshot(session, snapshot, tenant.redaction_salt)}  # type: ignore[arg-type]
    for name in ("Directory Sync Helper", "Automation Runner", "Legacy HR Connector"):
        assert results[name].level == "critical" and results[name].tier == "tier0", name
    assert "only-expired" in {f.code for f in results["Legacy HR Connector"].findings}
    assert "no-owner" in {f.code for f in results["Automation Runner"].findings}
    assert results["Mail Archiver (third-party)"].tier == "high"
    assert "foreign-powerful" in {f.code for f in results["Mail Archiver (third-party)"].findings}
    assert results["Intranet Search"].level == "high"
    critical = {a.label for a in results.values() if a.level == "critical"}
    assert critical == {"Directory Sync Helper", "Automation Runner", "Legacy HR Connector"}
    assert "Microsoft Graph" not in results  # nothing granted to it here


def test_api(client: object, engine: Engine, data_dir: Path) -> None:
    from fastapi.testclient import TestClient

    assert isinstance(client, TestClient)
    _session, snapshot, _tenant = _pemberton(engine, data_dir)
    response = client.get(f"/api/identity/snapshots/{snapshot.id}/workloads")  # type: ignore[attr-defined]
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["counts"]["critical"] == 3
    first = body["workloads"][0]
    assert first["level"] == "critical" and first["findings"] and "unknown" in first["usage"]
    assert "pemberton.example" not in response.text  # labels are redacted display names
