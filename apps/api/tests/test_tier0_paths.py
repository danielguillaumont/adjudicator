"""Paths to tier 0 (v4 M2): every planted route is found, and nothing else."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import Engine

from adjudicator.redaction import token
from adjudicator.tier0_paths import build_graph, find_paths
from adjudicator.tier0_store import snapshot_paths

ROOT = Path(__file__).resolve().parents[3]
EXPECTED = json.loads(
    (ROOT / "fixtures/pemberton-identity/expected.json").read_text(encoding="utf-8")
)
GA = "62e90394-69f5-4237-9190-012177145e10"
PRA = "e8611ab8-c189-46e8-94e1-60213ab1f814"
APP_ADMIN = "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3"
USER_ADMIN = "fe930be7-5e62-47db-91af-98c3a49a38b1"


def _stored_label(item: dict[str, str], salt: str) -> str:
    """People's names are stored as salted tokens; groups' and apps' are kept."""
    if item.get("kind", "member") in ("member", "guest"):
        return token("name", item["principal"], salt)
    return item["principal"]


def test_pemberton_tier0_set_is_exact(engine: Engine, data_dir: Path) -> None:
    from test_workload import _pemberton

    session, snapshot, tenant = _pemberton(engine, data_dir)
    salt = tenant.redaction_salt
    paths = snapshot_paths(session, snapshot, salt)  # type: ignore[arg-type]
    found = {p.node.label for p in paths}
    expected = {_stored_label(item, salt) for item in EXPECTED["tier0"]}
    assert found == expected
    decoys = {token("name", d["principal"], salt) for d in EXPECTED["notTier0"]} | {
        d["principal"] for d in EXPECTED["notTier0"]
    }
    assert not (found & decoys)
    by_label = {p.node.label: p for p in paths}
    noor = by_label[token("name", "Noor Halloran", salt)]
    assert [s.relation for s in noor.steps] == ["owner of"] and noor.steps[
        0
    ].target == "Tier-0 admins"
    assert "Global Administrator (active)" in noor.reason
    kasia = by_label[token("name", "Kasia Montague", salt)]
    assert kasia.steps[0].relation == "can act as"
    orla = by_label[token("name", "Orla Draycott", salt)]
    assert orla.direct and "eligible (PIM)" in orla.reason


def _graph(**kw: object):  # type: ignore[no-untyped-def]
    defaults: dict[str, object] = {
        "role_grants": [],
        "group_members": [],
        "group_owners": [],
        "app_owners": [],
        "tier0_apps": {},
    }
    defaults.update(kw)
    principals = defaults.pop("principals")
    return build_graph(principals=principals, **defaults)  # type: ignore[arg-type]


def _labels(graph: object) -> dict[str, int]:
    return {p.node.label: len(p.steps) for p in find_paths(graph)}  # type: ignore[arg-type]


def test_nested_groups_and_shortest_route() -> None:
    people = [
        ("u1", "U1", "member"),
        ("u2", "U2", "member"),
        ("g1", "G1", "group"),
        ("g2", "G2", "group"),
        ("g3", "G3", "group"),
    ]
    graph = _graph(
        principals=people,
        role_grants=[("g3", GA, "active", "/")],
        group_members=[("g1", "g2"), ("g2", "g3"), ("u1", "g1"), ("u2", "g3")],
    )
    assert _labels(graph) == {"G3": 0, "G2": 1, "U2": 1, "G1": 2, "U1": 3}


def test_cycles_terminate_and_dont_create_paths() -> None:
    people = [("a", "A", "group"), ("b", "B", "group"), ("u", "U", "member")]
    graph = _graph(principals=people, group_members=[("a", "b"), ("b", "a"), ("u", "a")])
    assert _labels(graph) == {}
    graph = _graph(
        principals=people,
        group_members=[("a", "b"), ("b", "a"), ("u", "a")],
        role_grants=[("b", PRA, "active", "/")],
    )
    assert _labels(graph) == {"B": 0, "A": 1, "U": 2}


def test_scoped_and_non_tier0_roles_dont_count() -> None:
    people = [("u", "U", "member"), ("v", "V", "member")]
    graph = _graph(
        principals=people,
        role_grants=[
            ("u", GA, "active", "/administrativeUnits/x"),
            ("v", USER_ADMIN, "active", "/"),
        ],
    )
    assert _labels(graph) == {}


def test_app_admins_reach_tier0_only_through_tier0_apps() -> None:
    people = [("u", "U", "member"), ("sp", "SP", "service_principal")]
    without = _graph(principals=people, role_grants=[("u", APP_ADMIN, "active", "/")])
    assert _labels(without) == {}
    with_app = _graph(
        principals=people,
        role_grants=[("u", APP_ADMIN, "eligible", "/")],
        tier0_apps={"sp": ["RoleManagement.ReadWrite.Directory"]},
    )
    paths = find_paths(with_app)
    assert {p.node.label for p in paths} == {"SP", "U"}
    u = next(p for p in paths if p.node.label == "U")
    assert u.sentence() == (
        "U can act as SP; SP: holds RoleManagement.ReadWrite.Directory "
        "(as good as Global Administrator)"
    )


def test_api_and_export(client: object, engine: Engine, data_dir: Path) -> None:
    from fastapi.testclient import TestClient
    from test_workload import _pemberton

    assert isinstance(client, TestClient)
    _session, snapshot, _tenant = _pemberton(engine, data_dir)
    response = client.get(f"/api/identity/snapshots/{snapshot.id}/tier0")  # type: ignore[attr-defined]
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["holders"] == 16 and body["direct"] == 8
    assert body["paths"][0]["direct"] is True
    csv = client.get(f"/api/identity/snapshots/{snapshot.id}/tier0", params={"format": "csv"})  # type: ignore[attr-defined]
    assert csv.status_code == 200 and csv.text.lstrip("﻿").startswith("Principal,Kind,Route")
    assert "pemberton.example" not in response.text + csv.text


def test_review_items_flag_grants_on_a_tier0_path(engine: Engine, data_dir: Path) -> None:
    from datetime import UTC, timedelta

    from test_workload import AT, _pemberton

    from adjudicator.campaigns import create_campaign, parse_scope
    from adjudicator.models import ReviewItem

    session, snapshot, tenant = _pemberton(engine, data_dir)
    now = AT if AT.tzinfo else AT.replace(tzinfo=UTC)
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Tier-0 check",
        scope=parse_scope(["privileged_roles", "other_roles", "groups", "app_permissions"], None),
        reviewers=None,
        due_at=now + timedelta(days=14),
        actor="tests",
        data_dir=data_dir,
        now=now,
        snapshot=snapshot,  # type: ignore[arg-type]
    )
    flagged: dict[str, set[str]] = {}
    for item in session.query(ReviewItem).filter_by(campaign_id=campaign.id):
        for rec in item.recommendations:
            if rec["code"] == "tier0_path":
                flagged.setdefault(item.resource_name, set()).add(item.principal_label)
    # Membership and ownership of the role-assignable group lead to GA.
    assert "Tier-0 admins" in flagged
    assert "Global Administrator" in flagged
    # Decoy groups and plain roles don't.
    assert "Identity admins" not in flagged and "Helpdesk operators" not in flagged
    assert "All staff" not in flagged
