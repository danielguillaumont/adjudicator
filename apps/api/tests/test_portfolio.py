"""Portfolio (v2 M4): every tenant on one screen, and tenant isolation."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.database import get_session_factory
from adjudicator.frameworks import sync_catalogs
from adjudicator.models import Tenant
from adjudicator.portfolio import QUIET_DAYS, SourceAge, TenantRow, attention_lines, build_portfolio

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
LARCHMONT = "3c9e1f47-8b2d-4e6a-9f05-7d1a2b4c6e80"


@pytest.fixture
def three_tenants(engine: Engine, data_dir: Path) -> dict[str, uuid.UUID]:
    with get_session_factory()() as session:
        sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
        demo.seed(session, data_dir)
        demo.seed_tcm(session, data_dir)
        reports = demo.seed_portfolio(session, data_dir)
        assert [r.imported for r in reports] == [11, 61]
        assert [r.imported for r in demo.seed_portfolio(session, data_dir)] == [0, 0]
        return {t.display_name.split()[0]: t.id for t in session.scalars(select(Tenant))}


def _row(tenant_name: str, **kw: object) -> TenantRow:
    tenant = Tenant(display_name=tenant_name, primary_domain="x.example", is_demo=True)
    fields: dict[str, object] = {
        "frameworks": {},
        "sources": [],
        "active_drift": None,
        "privileged_unreviewed": None,
        "access_summary": None,
        "last_writ_at": None,
    }
    fields.update(kw)
    return TenantRow(tenant=tenant, **fields)  # type: ignore[arg-type]


def test_attention_lines_are_plain_and_worst_first() -> None:
    row = _row(
        "A",
        frameworks={"nist-csf-2": {"failing": 2}, "cis-m365": {"failing": 1}},
        active_drift=1,
        privileged_unreviewed=3,
        sources=[
            SourceAge("maester", NOW, quiet=True),
            SourceAge("scubagear", None, quiet=False),
        ],
    )
    assert attention_lines(row) == [
        "3 failing controls across frameworks",
        "1 active configuration drift",
        "3 unreviewed privileged grants",
        f"No Maester collection in over {QUIET_DAYS} days",
    ]
    # A source never used is not a reason for attention; dockets show No evidence instead.
    assert attention_lines(_row("B", sources=[SourceAge("scubagear", None, False)])) == []


def test_portfolio_sorts_by_attention(three_tenants: dict[str, uuid.UUID]) -> None:
    with get_session_factory()() as session:
        rows = build_portfolio(session, NOW)
    names = [r.tenant.display_name for r in rows]
    assert sorted(names) == [
        "Harbourline Dental Group (fictional)",
        "Larchmont Legal LLP (fictional)",
        "Ostrander Precision Manufacturing (fictional)",
    ]
    by_name = {r.tenant.display_name.split()[0]: r for r in rows}
    larchmont = by_name["Larchmont"]
    assert {s.tool: s.quiet for s in larchmont.sources} == {"maester": True, "scubagear": False}
    assert larchmont.active_drift is None  # no TCM collection: unknown, not zero
    assert larchmont.privileged_unreviewed is None  # no identity snapshot
    ostrander = by_name["Ostrander"]
    assert ostrander.active_drift == 1
    assert [s.tool for s in ostrander.sources] == ["maester", "scubagear", "prowler", "tcm"]
    assert "1 active configuration drift" in ostrander.attention
    assert "1 conflicting control: sources disagree" in ostrander.attention
    harbourline = by_name["Harbourline"]
    assert harbourline.active_drift == 0
    for row in rows:
        assert row.attention == attention_lines(row)
    assert [r.sort_key() for r in rows] == sorted(r.sort_key() for r in rows)


def test_portfolio_api(three_tenants: dict[str, uuid.UUID], client: TestClient) -> None:
    body = client.get("/api/portfolio").json()
    assert body["quietDays"] == QUIET_DAYS
    assert {f["key"] for f in body["frameworks"]} >= {"nist-csf-2", "cis-m365"}
    assert len(body["tenants"]) == 3
    first = body["tenants"][0]
    assert set(first) == {
        "tenant",
        "frameworks",
        "sources",
        "activeDrift",
        "privilegedUnreviewed",
        "accessSummary",
        "lastWritAt",
        "attention",
    }
    assert "@" not in json.dumps(body["tenants"])  # no UPNs on the portfolio


def test_without_tenant_id_the_first_tenant_by_name_is_used(
    three_tenants: dict[str, uuid.UUID], client: TestClient
) -> None:
    default = client.get("/api/tcm/drifts").json()
    assert default["tenant"]["displayName"].startswith("Harbourline")
    chosen = client.get("/api/tcm/drifts", params={"tenantId": str(three_tenants["Ostrander"])})
    assert chosen.json()["tenant"]["displayName"].startswith("Ostrander")


# Every tenant-scoped read, with what identifies the rows it returns.
SCOPED_READS = [
    ("/api/runs?limit=500", lambda b: {r["tenantId"] for r in b}),
    ("/api/tcm/drifts", lambda b: {b["tenant"]["id"]}),
    ("/api/ledger?limit=200", lambda b: {e["tenantId"] for e in b["entries"] if e["tenantId"]}),
    ("/api/identity/snapshots", lambda b: {b["tenant"]["id"]} if b["tenant"] else set()),
    ("/api/access/campaigns", lambda b: {b["tenant"]["id"]} if b.get("tenant") else set()),
    ("/api/alerts", lambda b: {b["tenant"]["id"]}),
    ("/api/overview", lambda b: {b["tenant"]["id"]}),
    ("/api/dockets/nist-csf-2", lambda b: {b["tenantId"]}),
    ("/api/dockets/nist-csf-2/controls/PR.AA-03", lambda b: {b["tenantId"]}),
    ("/api/exceptions", lambda b: {b["tenantId"]}),
    ("/api/writs", lambda b: {b["tenant"]["id"]} if b.get("tenant") else set()),
]


@pytest.mark.parametrize(("path", "ids"), SCOPED_READS)
def test_tenant_scoped_reads_never_leak_another_tenant(
    three_tenants: dict[str, uuid.UUID], client: TestClient, path: str, ids: object
) -> None:
    for tenant_id in three_tenants.values():
        sep = "&" if "?" in path else "?"
        response = client.get(f"{path}{sep}tenantId={tenant_id}")
        assert response.status_code == 200, (path, response.text)
        found = ids(response.json())  # type: ignore[operator]
        assert found <= {str(tenant_id)}, (path, found)
