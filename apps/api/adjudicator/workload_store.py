"""Workload identity assessments for a stored identity snapshot (v4 M1)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.identity_store import principal_view
from adjudicator.models import AccessGrant, IdentitySnapshot, Principal, Resource
from adjudicator.workload import USAGE_UNKNOWN, Assessment, Credential, WorkloadInput, assess_all


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def workload_inputs(session: Session, snapshot: IdentitySnapshot, salt: str) -> list[WorkloadInput]:
    """One input per service principal in the snapshot."""
    permissions: dict[Any, dict[str, list[str]]] = defaultdict(
        lambda: {"graph": [], "other": [], "delegated": []}
    )
    rows = session.execute(
        select(AccessGrant, Resource)
        .join(Resource, AccessGrant.resource_id == Resource.id)
        .where(
            AccessGrant.snapshot_id == snapshot.id,
            AccessGrant.assignment_type.in_(("app_permission", "delegated_grant")),
        )
    ).all()
    for grant, resource in rows:
        attributes = resource.attributes or {}
        value = str(attributes.get("permission") or resource.display_name)
        is_graph = str(attributes.get("api") or "") == "Microsoft Graph"
        bucket = permissions[grant.principal_id]
        if grant.assignment_type == "app_permission":
            bucket["graph" if is_graph else "other"].append(value)
        elif is_graph and grant.scope == "all users":
            bucket["delegated"].append(value)

    inputs = []
    for principal in session.scalars(
        select(Principal).where(
            Principal.snapshot_id == snapshot.id, Principal.kind == "service_principal"
        )
    ):
        attributes = principal.attributes or {}
        bucket = permissions.get(principal.id, {"graph": [], "other": [], "delegated": []})
        if not attributes.get("registeredHere") and not any(bucket.values()):
            continue  # Microsoft's and others' apps with nothing granted here
        view = principal_view(principal, salt)
        home = attributes.get("homeTenant")
        inputs.append(
            WorkloadInput(
                key=view["key"],
                label=view["label"],
                registered_here=bool(attributes.get("registeredHere")),
                home_tenant=home if isinstance(home, bool) else None,
                enabled=principal.enabled,
                owners=len(attributes.get("owners") or []),
                credentials=[
                    Credential(
                        kind="certificate" if c.get("type") == "certificate" else "secret",
                        start=_time(c.get("startDateTime")),
                        end=_time(c.get("endDateTime")),
                    )
                    for c in attributes.get("credentials") or []
                    if isinstance(c, dict)
                ],
                graph_app_permissions=bucket["graph"],
                other_app_permissions=bucket["other"],
                delegated_all_users=bucket["delegated"],
            )
        )
    return inputs


def assess_snapshot(session: Session, snapshot: IdentitySnapshot, salt: str) -> list[Assessment]:
    return assess_all(workload_inputs(session, snapshot, salt), snapshot.taken_at)


def as_json(assessment: Assessment) -> dict[str, Any]:
    return {
        "key": assessment.key,
        "label": assessment.label,
        "level": assessment.level,
        "tier": assessment.tier,
        "permissions": assessment.permissions,
        "findings": [
            {"code": f.code, "level": f.level, "message": f.message} for f in assessment.findings
        ],
        "usage": USAGE_UNKNOWN,
    }
