"""Paths to tier 0 for a stored identity snapshot (v4 M2)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.identity_store import principal_view
from adjudicator.models import AccessGrant, IdentitySnapshot, Principal, Resource
from adjudicator.redaction import token
from adjudicator.tier0_paths import TIER0_ROLES, Path, build_graph, find_paths
from adjudicator.workload import TIER0_APP_PERMISSIONS


def snapshot_paths(session: Session, snapshot: IdentitySnapshot, salt: str) -> list[Path]:
    return _analyse(session, snapshot, salt)[0]


def grant_routes(session: Session, snapshot: IdentitySnapshot, salt: str) -> dict[str, str]:
    """Resource keys whose grants lead to tier 0, with the plain-English route.

    A tier-0 role (at directory scope), a tier-0-equivalent Graph permission, or
    any group that is itself on a path: being a member or owner of it leads there.
    """
    paths, group_objects, tier0_permission_keys = _analyse(session, snapshot, salt)
    routes: dict[str, str] = {}
    for path in paths:
        object_id = group_objects.get(path.node.key)
        if object_id is not None:
            routes[f"group:{object_id}"] = path.sentence()
    for template, name in TIER0_ROLES.items():
        routes[f"role:{template}"] = f"{name} is a tier-0 role"
    for key in tier0_permission_keys:
        routes[key] = "this permission is as good as Global Administrator"
    return routes


def _analyse(
    session: Session, snapshot: IdentitySnapshot, salt: str
) -> tuple[list[Path], dict[str, str], set[str]]:
    principals = list(
        session.scalars(select(Principal).where(Principal.snapshot_id == snapshot.id))
    )
    by_object = {p.object_id: p for p in principals}
    by_token = {token("id", p.object_id, salt): p for p in principals}
    keys = {p.id: principal_view(p, salt)["key"] for p in principals}

    role_grants: list[tuple[str, str, str, str]] = []
    members: list[tuple[str, str]] = []
    owners: list[tuple[str, str]] = []
    tier0_apps: dict[str, list[str]] = {}
    tier0_permission_keys: set[str] = set()
    rows = session.execute(
        select(AccessGrant, Resource)
        .join(Resource, AccessGrant.resource_id == Resource.id)
        .where(AccessGrant.snapshot_id == snapshot.id)
    ).all()
    for grant, resource in rows:
        holder = keys[grant.principal_id]
        if resource.kind == "directory_role":
            template = resource.resource_key.removeprefix("role:")
            role_grants.append((holder, template, grant.assignment_type, grant.scope))
        elif resource.kind == "group":
            group = by_object.get(resource.resource_key.removeprefix("group:"))
            if group is None:
                continue
            pair = (holder, keys[group.id])
            if grant.assignment_type == "member":
                members.append(pair)
            elif grant.assignment_type == "owner":
                owners.append(pair)
        elif resource.kind == "app_role" and grant.assignment_type == "app_permission":
            attributes = resource.attributes or {}
            permission = str(attributes.get("permission") or "")
            if attributes.get("api") == "Microsoft Graph" and permission in TIER0_APP_PERMISSIONS:
                tier0_apps.setdefault(holder, []).append(permission)
                tier0_permission_keys.add(resource.resource_key)

    app_owners: list[tuple[str, str]] = []
    for sp in principals:
        if sp.kind != "service_principal":
            continue
        for owner_token in (sp.attributes or {}).get("owners") or []:
            owner = by_token.get(str(owner_token))
            if owner is not None:
                app_owners.append((keys[owner.id], keys[sp.id]))

    graph = build_graph(
        principals=[(keys[p.id], p.display_name_redacted, p.kind) for p in principals],
        role_grants=role_grants,
        group_members=members,
        group_owners=owners,
        app_owners=app_owners,
        tier0_apps=tier0_apps,
    )
    group_objects = {keys[p.id]: p.object_id for p in principals if p.kind == "group"}
    return find_paths(graph), group_objects, tier0_permission_keys


def as_json(path: Path) -> dict[str, Any]:
    return {
        "key": path.node.key,
        "label": path.node.label,
        "kind": path.node.kind,
        "direct": path.direct,
        "reason": path.reason,
        "steps": [{"from": s.source, "relation": s.relation, "to": s.target} for s in path.steps],
        "sentence": path.sentence(),
    }
