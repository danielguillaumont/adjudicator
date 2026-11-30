"""Store identity snapshots and read them back as redacted views.

A snapshot is stored once per tenant and artifact (content-addressed, like a
run), normalised into principals, resources and grants, and ledgered as
``identity.snapshot``. Every view here is safe to return from the API: users
appear as UPN tokens, objects as ``id-`` tokens, and raw object IDs never leave
this module. ``whois`` is the one exception, for the local CLI only.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.artifacts import read_blob, store_artifact
from adjudicator.identity import (
    GLOBAL_ADMIN_TEMPLATE,
    Normalised,
    RawSnapshotProblem,
    normalise,
)
from adjudicator.identity import diff as diff_fingerprints
from adjudicator.models import (
    AccessGrant,
    Artifact,
    IdentitySnapshot,
    Principal,
    Resource,
    Tenant,
)
from adjudicator.parsers.common import MAX_UPLOAD_BYTES, check_json_depth
from adjudicator.provenance import canonical_bytes
from adjudicator.redaction import redact, token

TOOL: Final = "graph_identity"
EXPIRY_WARNING_DAYS: Final = 30
SCOPE_LABELS: Final = {"/": "Whole directory"}


class SnapshotRefused(ValueError):
    """A snapshot that can't be stored, with a message that says why."""


@dataclass(frozen=True)
class StoreOutcome:
    snapshot: IdentitySnapshot
    created: bool
    message: str


def load_raw(data: bytes) -> dict[str, Any]:
    """Parse a raw snapshot file with the same limits as uploads."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise SnapshotRefused(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    try:
        text = data.decode("utf-8-sig")
        check_json_depth(text)
        raw = json.loads(text)
    except (UnicodeDecodeError, ValueError) as error:
        raise SnapshotRefused(f"This isn't a readable identity snapshot: {error}") from None
    if not isinstance(raw, dict):
        raise SnapshotRefused("This isn't an identity snapshot.")
    return raw


def store_snapshot(
    session: Session,
    *,
    tenant: Tenant,
    raw: dict[str, Any],
    data_dir: Path,
    actor: str,
) -> StoreOutcome:
    """Store one raw snapshot. Commits; storing the same snapshot twice is a no-op."""
    claimed = str(raw.get("tenantId") or "")
    if tenant.tenant_guid and claimed.lower() != tenant.tenant_guid.lower():
        raise SnapshotRefused(
            f"This snapshot is from another tenant, not {tenant.display_name}. "
            "Collect it with that tenant's ID."
        )
    try:
        normalised = normalise(raw, tenant.redaction_salt)
    except RawSnapshotProblem as error:
        raise SnapshotRefused(str(error)) from None
    data = canonical_bytes(raw)
    artifact = store_artifact(session, data_dir, data, "application/json")
    existing = session.scalar(
        select(IdentitySnapshot).where(
            IdentitySnapshot.tenant_id == tenant.id,
            IdentitySnapshot.artifact_sha256 == artifact.sha256,
        )
    )
    if existing is not None:
        session.rollback()
        return StoreOutcome(
            existing, False, f"Already stored: {describe(existing)}. Nothing changed."
        )

    snapshot = IdentitySnapshot(
        tenant_id=tenant.id,
        taken_at=normalised.taken_at,
        completeness="complete" if normalised.complete else "partial",
        missing_scopes=normalised.missing,
        unknowns=normalised.unknowns,
        counts=normalised.counts(),
        artifact_sha256=artifact.sha256,
        collector_version=str(raw.get("collector") or "unknown")[:50],
    )
    session.add(snapshot)
    session.flush()
    _store_rows(session, snapshot, normalised)
    ledger.append(
        session,
        entry_type="identity.snapshot",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "snapshotId": str(snapshot.id),
            "tool": TOOL,
            "collector": snapshot.collector_version,
            "takenAt": snapshot.taken_at.isoformat(),
            "artifactSha256": artifact.sha256,
            "completeness": snapshot.completeness,
            "missingPermissions": sorted({m["permission"] for m in normalised.missing}),
            "unknown": sorted(normalised.unknowns),
            "counts": snapshot.counts,
        },
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        winner = session.scalar(
            select(IdentitySnapshot).where(
                IdentitySnapshot.tenant_id == tenant.id,
                IdentitySnapshot.artifact_sha256 == artifact.sha256,
            )
        )
        if winner is None:
            raise
        return StoreOutcome(winner, False, f"Already stored: {describe(winner)}.")
    # A new snapshot settles revocations planned or carried out before it.
    from adjudicator.remediation_store import settle

    settle(session, tenant=tenant, snapshot=snapshot, data_dir=data_dir, actor=actor)
    session.commit()
    return StoreOutcome(
        snapshot, True, f"Stored the {describe(snapshot)} for {tenant.display_name}."
    )


def describe(snapshot: IdentitySnapshot) -> str:
    counts = snapshot.counts or {}
    return (
        f"identity snapshot of {snapshot.taken_at:%Y-%m-%d %H:%M} UTC "
        f"({counts.get('members', 0)} members, {counts.get('guests', 0)} guests, "
        f"{counts.get('grants', 0)} grants, {snapshot.completeness})"
    )


def _store_rows(session: Session, snapshot: IdentitySnapshot, normalised: Normalised) -> None:
    principal_ids: dict[str, uuid.UUID] = {}
    for p in normalised.principals:
        row = Principal(
            id=uuid.uuid4(),
            snapshot_id=snapshot.id,
            object_id=p.object_id,
            kind=p.kind,
            display_name_redacted=p.display_name_redacted[:300],
            upn_redacted=p.upn_redacted,
            enabled=p.enabled,
            created_at=p.created_at,
            last_sign_in=p.last_sign_in,
            sign_in_unknown_reason=p.sign_in_unknown_reason,
            home_domain=p.home_domain,
            attributes=p.attributes,
        )
        principal_ids[p.object_id] = row.id
        session.add(row)
    resource_ids: dict[str, uuid.UUID] = {}
    for r in normalised.resources:
        resource = Resource(
            id=uuid.uuid4(),
            snapshot_id=snapshot.id,
            resource_key=r.resource_key,
            kind=r.kind,
            display_name=r.display_name[:300],
            privileged=r.privileged,
            attributes=r.attributes,
        )
        resource_ids[r.resource_key] = resource.id
        session.add(resource)
    session.flush()
    session.add_all(
        AccessGrant(
            snapshot_id=snapshot.id,
            principal_id=principal_ids[g.principal_object_id],
            resource_id=resource_ids[g.resource_key],
            assignment_type=g.assignment_type,
            scope=g.scope[:300],
            grant_fingerprint=g.fingerprint,
            attributes=g.attributes,
        )
        for g in normalised.grants
    )
    session.flush()


# ------------------------------------------------------------------ queries


def list_snapshots(session: Session, tenant_id: uuid.UUID) -> list[IdentitySnapshot]:
    return list(
        session.scalars(
            select(IdentitySnapshot)
            .where(IdentitySnapshot.tenant_id == tenant_id)
            .order_by(IdentitySnapshot.taken_at.desc())
        )
    )


def get_snapshot(session: Session, snapshot_id: uuid.UUID) -> IdentitySnapshot | None:
    return session.get(IdentitySnapshot, snapshot_id)


def snapshot_summary(snapshot: IdentitySnapshot) -> dict[str, Any]:
    return {
        "id": str(snapshot.id),
        "tenantId": str(snapshot.tenant_id),
        "takenAt": snapshot.taken_at,
        "completeness": snapshot.completeness,
        "missing": snapshot.missing_scopes,
        "unknowns": snapshot.unknowns,
        "counts": snapshot.counts,
    }


def principal_view(principal: Principal, salt: str) -> dict[str, Any]:
    person = principal.kind in ("member", "guest")
    label = (
        principal.upn_redacted
        if person and principal.upn_redacted
        else principal.display_name_redacted
    )
    attributes = dict(principal.attributes or {})
    return {
        "key": token("id", principal.object_id, salt),
        "kind": principal.kind,
        "label": label,
        "enabled": principal.enabled,
        "createdAt": principal.created_at,
        "lastSignIn": principal.last_sign_in,
        "signInUnknownReason": principal.sign_in_unknown_reason,
        "homeDomain": principal.home_domain,
        "owners": attributes.get("owners"),
        "credentials": attributes.get("credentials"),
    }


def resource_view(resource: Resource, salt: str) -> dict[str, Any]:
    return {
        "key": token("id", resource.resource_key, salt),
        "kind": resource.kind,
        "name": resource.display_name,
        "privileged": resource.privileged,
    }


def grant_view(grant: AccessGrant, salt: str) -> dict[str, Any]:
    attributes = {
        k: v
        for k, v in (grant.attributes or {}).items()
        if k in ("expires", "granted", "consentType")
    }
    return {
        "fingerprint": grant.grant_fingerprint,
        "assignmentType": grant.assignment_type,
        "scope": SCOPE_LABELS.get(grant.scope, redact(grant.scope, salt)),
        "principal": principal_view(grant.principal, salt),
        "resource": resource_view(grant.resource, salt),
        "attributes": attributes,
    }


def _grants(session: Session, snapshot_id: uuid.UUID) -> list[AccessGrant]:
    return list(
        session.scalars(
            select(AccessGrant)
            .join(Resource, AccessGrant.resource_id == Resource.id)
            .where(AccessGrant.snapshot_id == snapshot_id)
            .order_by(Resource.display_name, AccessGrant.grant_fingerprint)
        )
    )


def snapshot_detail(session: Session, snapshot: IdentitySnapshot, salt: str) -> dict[str, Any]:
    """Summary plus what a reviewer looks at first: privileged roles, apps, guests."""
    grants = _grants(session, snapshot.id)
    roles: dict[str, dict[str, Any]] = {}
    for grant in grants:
        resource = grant.resource
        if resource.kind != "directory_role" or not resource.privileged:
            continue
        entry = roles.setdefault(
            resource.resource_key,
            {"role": resource_view(resource, salt), "holders": []},
        )
        entry["holders"].append(
            {
                "assignmentType": grant.assignment_type,
                "scope": SCOPE_LABELS.get(grant.scope, grant.scope),
                "principal": principal_view(grant.principal, salt),
            }
        )
    role_list = sorted(
        roles.values(),
        key=lambda r: (
            r["role"]["key"] != token("id", f"role:{GLOBAL_ADMIN_TEMPLATE}", salt),
            r["role"]["name"],
        ),
    )
    for role in role_list:
        role["holders"].sort(key=lambda h: (h["principal"]["kind"], h["principal"]["label"]))

    apps = _apps(session, snapshot, grants, salt)
    guests = _guests(session, snapshot)
    return {
        **snapshot_summary(snapshot),
        "privilegedRoles": role_list,
        "apps": apps,
        "guestDomains": guests,
    }


def _apps(
    session: Session, snapshot: IdentitySnapshot, grants: Sequence[AccessGrant], salt: str
) -> list[dict[str, Any]]:
    permissions: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for grant in grants:
        if grant.assignment_type in ("app_permission", "delegated_grant"):
            permissions[grant.principal_id].append(
                {
                    "name": grant.resource.display_name,
                    "type": grant.assignment_type,
                    "privileged": grant.resource.privileged,
                    "scope": SCOPE_LABELS.get(grant.scope, grant.scope),
                }
            )
    horizon = snapshot.taken_at + timedelta(days=EXPIRY_WARNING_DAYS)
    out = []
    for sp in session.scalars(
        select(Principal).where(
            Principal.snapshot_id == snapshot.id, Principal.kind == "service_principal"
        )
    ):
        attributes = sp.attributes or {}
        if not attributes.get("registeredHere") and sp.id not in permissions:
            continue
        credentials = attributes.get("credentials") or []
        ends = [
            datetime.fromisoformat(c["endDateTime"]) for c in credentials if c.get("endDateTime")
        ]
        upcoming = [end for end in ends if snapshot.taken_at <= end <= horizon]
        out.append(
            {
                **principal_view(sp, salt),
                "registeredHere": bool(attributes.get("registeredHere")),
                "ownerCount": len(attributes.get("owners") or []),
                "permissions": sorted(permissions.get(sp.id, []), key=lambda p: p["name"]),
                "credentialExpiringSoon": min(upcoming) if upcoming else None,
                "credentialExpired": any(end < snapshot.taken_at for end in ends),
            }
        )
    out.sort(
        key=lambda a: (
            not any(p["privileged"] for p in a["permissions"]),
            a["label"].lower(),
        )
    )
    return out


def _guests(session: Session, snapshot: IdentitySnapshot) -> list[dict[str, Any]]:
    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"guests": 0, "disabled": 0})
    for guest in session.scalars(
        select(Principal).where(Principal.snapshot_id == snapshot.id, Principal.kind == "guest")
    ):
        domain = guest.home_domain or "unknown"
        counts[domain]["guests"] += 1
        if guest.enabled is False:
            counts[domain]["disabled"] += 1
    return [
        {"domain": d, **c} for d, c in sorted(counts.items(), key=lambda i: (-i[1]["guests"], i[0]))
    ]


def snapshot_grants(
    session: Session,
    snapshot: IdentitySnapshot,
    salt: str,
    *,
    privileged_only: bool = False,
    principal_kind: str | None = None,
) -> list[dict[str, Any]]:
    out = []
    for grant in _grants(session, snapshot.id):
        if privileged_only and not grant.resource.privileged:
            continue
        if principal_kind and grant.principal.kind != principal_kind:
            continue
        out.append(grant_view(grant, salt))
    return out


def snapshot_diff(
    session: Session, before: IdentitySnapshot, after: IdentitySnapshot, salt: str
) -> dict[str, Any]:
    """Grants added and removed from ``before`` to ``after``."""
    old = {g.grant_fingerprint: g for g in _grants(session, before.id)}
    new = {g.grant_fingerprint: g for g in _grants(session, after.id)}
    added, removed = [], []
    for change in diff_fingerprints(old, new):
        if change.change == "added":
            added.append(grant_view(new[change.fingerprint], salt))
        else:
            removed.append(grant_view(old[change.fingerprint], salt))

    def order(view: dict[str, Any]) -> tuple[bool, str, str]:
        return (
            not view["resource"]["privileged"],
            view["resource"]["name"],
            view["principal"]["label"],
        )

    added.sort(key=order)
    removed.sort(key=order)
    return {
        "from": snapshot_summary(before),
        "to": snapshot_summary(after),
        "added": added,
        "removed": removed,
    }


# -------------------------------------------------------- local-only lookup


def whois(session: Session, data_dir: Path, tenant: Tenant, label: str) -> list[dict[str, str]]:
    """Resolve a token back to names, from the newest raw snapshot. CLI only.

    The API never calls this. It exists so the owner, on the machine that holds
    the data, can find out who ``user-3f9a…`` is.
    """
    snapshot = session.scalar(
        select(IdentitySnapshot)
        .where(IdentitySnapshot.tenant_id == tenant.id)
        .order_by(IdentitySnapshot.taken_at.desc())
    )
    if snapshot is None:
        return []
    artifact = session.get(Artifact, snapshot.artifact_sha256)
    if artifact is None:
        return []
    raw = json.loads(read_blob(data_dir, artifact))
    salt = tenant.redaction_salt
    wanted = label.strip().lower()
    matches = []
    for user in raw.get("sections", {}).get("users", []):
        upn = str(user.get("userPrincipalName") or "")
        object_id = str(user.get("id") or "")
        names = {
            token("user", upn, salt),
            token("name", str(user.get("displayName") or upn), salt),
            token("id", object_id, salt),
        }
        if wanted in names:
            matches.append(
                {"displayName": str(user.get("displayName") or ""), "userPrincipalName": upn}
            )
    for kind in ("groups", "servicePrincipals"):
        for obj in raw.get("sections", {}).get(kind, []):
            if token("id", str(obj.get("id") or ""), salt) == wanted:
                matches.append({"displayName": str(obj.get("displayName") or ""), "kind": kind})
    return matches
