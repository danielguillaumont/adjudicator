"""Conditional Access snapshots: resolve, redact, store and compare (v5 M1)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.artifacts import read_blob, store_artifact
from adjudicator.campaigns import latest_snapshot
from adjudicator.conditional_access import Resolve, diff, normalise, render, state_word
from adjudicator.models import Artifact, CaSnapshot, Principal, Resource, Tenant
from adjudicator.provenance import canonical_bytes
from adjudicator.redaction import token

SNAPSHOT_SCHEMA: Final = "adjudicator.ca-snapshot/1"
# Built-in role template IDs are public Microsoft constants; names for the common ones
# keep policies readable before an identity snapshot exists.
ROLE_NAMES: Final = {
    "62e90394-69f5-4237-9190-012177145e10": "Global Administrator",
    "e8611ab8-c189-46e8-94e1-60213ab1f814": "Privileged Role Administrator",
    "7be44c8a-adaf-4e2a-84d6-ab2649e08a13": "Privileged Authentication Administrator",
    "194ae4cb-b126-40b2-bd5b-6091b380977d": "Security Administrator",
    "f28a1f50-f6e7-4571-818b-6a12f2af6b6c": "SharePoint Administrator",
    "29232cdf-9323-42fd-ade2-1d097af3e4de": "Exchange Administrator",
    "fe930be7-5e62-47db-91af-98c3a49a38b1": "User Administrator",
    "9b895d92-2cd3-44c7-9d02-a6ac2d5ea5c3": "Application Administrator",
    "158c047a-c907-4556-b7ef-446551a6b5f7": "Cloud Application Administrator",
    "b0f54661-2d74-4c50-afa3-1ec803f12efe": "Billing Administrator",
    "729827e3-9c14-49f7-bb1b-9608f156bbb8": "Helpdesk Administrator",
    "f2ef992c-3afb-46b9-b7cf-a126ee74c451": "Global Reader",
    "b1be1c3e-b65d-4f19-8427-f6fa0d97feb9": "Conditional Access Administrator",
}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def resolver(session: Session, tenant: Tenant, raw: dict[str, Any]) -> Resolve:
    """Labels for the IDs a policy refers to. People stay redacted; unknown IDs are tokens."""
    salt = tenant.redaction_salt
    people: dict[str, str] = {}
    groups: dict[str, str] = {}
    apps: dict[str, str] = {}
    roles: dict[str, str] = dict(ROLE_NAMES)
    snapshot = latest_snapshot(session, tenant)
    if snapshot is not None:
        for p in session.scalars(select(Principal).where(Principal.snapshot_id == snapshot.id)):
            if p.kind in ("member", "guest"):
                people[p.object_id] = p.upn_redacted or p.display_name_redacted
            elif p.kind == "group":
                groups[p.object_id] = p.display_name_redacted
            elif p.kind == "service_principal":
                app_token = (p.attributes or {}).get("appId")
                if app_token:
                    apps[str(app_token)] = p.display_name_redacted
        for r in session.scalars(
            select(Resource).where(
                Resource.snapshot_id == snapshot.id, Resource.kind == "directory_role"
            )
        ):
            roles[r.resource_key.removeprefix("role:")] = r.display_name
    locations = {
        str(n.get("id")): str(n.get("displayName") or "a named location")
        for n in raw.get("namedLocations") or []
        if isinstance(n, dict) and n.get("id")
    }

    def resolve(kind: str, value: str) -> str:
        if kind == "user":
            return f"user {people.get(value) or token('user', value, salt)}"
        if kind == "group":
            return (
                f"group {groups[value]}" if value in groups else f"group {token('id', value, salt)}"
            )
        if kind == "role":
            return f"role {roles.get(value) or 'with template ' + value[:8]}"
        if kind == "app":
            return apps.get(token("id", value, salt)) or f"app {value}"
        if kind == "location":
            return locations.get(value) or f"location {token('id', value, salt)}"
        return f"{kind} {token('id', value, salt)}"

    return resolve


def normalise_raw(session: Session, tenant: Tenant, raw: dict[str, Any]) -> dict[str, Any]:
    resolve = resolver(session, tenant, raw)
    salt = tenant.redaction_salt
    policies = []
    for policy in raw.get("policies") or []:
        if not isinstance(policy, dict):
            continue
        p = normalise(policy, resolve)
        p["id"] = token("id", p["id"], salt) if p["id"] else ""
        policies.append(p)
    policies.sort(key=lambda p: (p["name"].lower(), p["id"]))
    return {
        "schema": SNAPSHOT_SCHEMA,
        "takenAt": raw.get("takenAt"),
        "policies": policies,
        "missing": list(raw.get("missing") or []),
    }


def latest(session: Session, tenant: Tenant) -> CaSnapshot | None:
    return session.scalar(
        select(CaSnapshot)
        .where(CaSnapshot.tenant_id == tenant.id)
        .order_by(CaSnapshot.taken_at.desc())
        .limit(1)
    )


def snapshots(session: Session, tenant: Tenant) -> list[CaSnapshot]:
    return list(
        session.scalars(
            select(CaSnapshot)
            .where(CaSnapshot.tenant_id == tenant.id)
            .order_by(CaSnapshot.taken_at.desc())
        )
    )


def content(session: Session, data_dir: Path, snapshot: CaSnapshot) -> dict[str, Any]:
    artifact = session.get(Artifact, snapshot.artifact_sha256)
    if artifact is None:
        raise LookupError("The snapshot's stored policies are missing.")
    data: dict[str, Any] = json.loads(read_blob(data_dir, artifact))
    return data


def store(
    session: Session,
    *,
    tenant: Tenant,
    raw: dict[str, Any],
    data_dir: Path,
    actor: str,
) -> tuple[CaSnapshot, bool]:
    """Store a snapshot unless it's identical to the latest one. Returns (snapshot, created)."""
    taken = _aware(datetime.fromisoformat(str(raw["takenAt"]).replace("Z", "+00:00")))
    document = normalise_raw(session, tenant, raw)
    data = canonical_bytes({k: v for k, v in document.items() if k != "takenAt"})
    previous = latest(session, tenant)
    if previous is not None and _aware(previous.taken_at) <= taken:
        before = content(session, data_dir, previous)
        same = canonical_bytes({k: v for k, v in before.items() if k != "takenAt"}) == data
        if same:
            return previous, False
    artifact = store_artifact(session, data_dir, canonical_bytes(document), "application/json")
    snapshot = CaSnapshot(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        taken_at=taken,
        artifact_sha256=artifact.sha256,
        policy_count=len(document["policies"]),
        missing=document["missing"],
    )
    session.add(snapshot)
    session.flush()
    changes = (
        diff(content(session, data_dir, previous)["policies"], document["policies"])
        if previous
        else []
    )
    ledger.append(
        session,
        entry_type="ca.snapshot",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "snapshotId": str(snapshot.id),
            "takenAt": taken.isoformat(),
            "artifactSha256": artifact.sha256,
            "policies": snapshot.policy_count,
            "changes": len(changes),
            "previousSnapshotId": str(previous.id) if previous else None,
        },
    )
    session.commit()
    return snapshot, True


def view(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "state": p["state"],
            "stateLabel": state_word(p["state"]),
            "text": render(p),
            "modified": p.get("modified"),
        }
        for p in document["policies"]
    ]
