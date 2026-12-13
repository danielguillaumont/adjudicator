"""Authentication methods snapshots and Secure Score days: store and read (v5 M2)."""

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
from adjudicator.ca_store import resolver
from adjudicator.models import Artifact, AuthMethodsSnapshot, SecureScoreDay, Tenant
from adjudicator.posture import diff_methods, normalise_methods, normalise_score
from adjudicator.provenance import canonical_bytes

AUTH_METHODS_DOC: Final = "adjudicator.auth-methods/1"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _taken(raw: dict[str, Any]) -> datetime:
    return _aware(datetime.fromisoformat(str(raw["takenAt"]).replace("Z", "+00:00")))


# ------------------------------------------------------- authentication methods


def auth_snapshots(session: Session, tenant: Tenant) -> list[AuthMethodsSnapshot]:
    return list(
        session.scalars(
            select(AuthMethodsSnapshot)
            .where(AuthMethodsSnapshot.tenant_id == tenant.id)
            .order_by(AuthMethodsSnapshot.taken_at.desc())
        )
    )


def auth_content(session: Session, data_dir: Path, snapshot: AuthMethodsSnapshot) -> dict[str, Any]:
    artifact = session.get(Artifact, snapshot.artifact_sha256)
    if artifact is None:
        raise LookupError("The snapshot's stored policy is missing.")
    data: dict[str, Any] = json.loads(read_blob(data_dir, artifact))
    return data


def store_auth_methods(
    session: Session, *, tenant: Tenant, raw: dict[str, Any], data_dir: Path, actor: str
) -> tuple[AuthMethodsSnapshot, bool, list[str]]:
    """Store unless identical to the latest. Returns (snapshot, created, change lines)."""
    taken = _taken(raw)
    document = {
        "schema": AUTH_METHODS_DOC,
        **normalise_methods(raw.get("policy") or {}, resolver(session, tenant, {})),
    }
    existing = auth_snapshots(session, tenant)
    previous = existing[0] if existing else None
    changes: list[str] = []
    if previous is not None:
        before = auth_content(session, data_dir, previous)
        if canonical_bytes(before) == canonical_bytes(document):
            return previous, False, []
        changes = diff_methods(before, document)
    artifact = store_artifact(session, data_dir, canonical_bytes(document), "application/json")
    snapshot = AuthMethodsSnapshot(
        id=uuid.uuid4(), tenant_id=tenant.id, taken_at=taken, artifact_sha256=artifact.sha256
    )
    session.add(snapshot)
    session.flush()
    ledger.append(
        session,
        entry_type="auth_methods.snapshot",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "snapshotId": str(snapshot.id),
            "takenAt": taken.isoformat(),
            "artifactSha256": artifact.sha256,
            "changes": changes,
        },
    )
    session.commit()
    return snapshot, True, changes


# ---------------------------------------------------------------- Secure Score


def score_days(session: Session, tenant: Tenant) -> list[SecureScoreDay]:
    return list(
        session.scalars(
            select(SecureScoreDay)
            .where(SecureScoreDay.tenant_id == tenant.id)
            .order_by(SecureScoreDay.day)
        )
    )


def record_scores(
    session: Session, *, tenant: Tenant, raw: dict[str, Any], data_dir: Path, actor: str
) -> int:
    """Keep every day Microsoft reports that isn't stored yet. Days already kept never change."""
    known = {d.day for d in score_days(session, tenant)}
    added: list[dict[str, Any]] = []
    for item in raw.get("scores") or []:
        if not isinstance(item, dict):
            continue
        day = normalise_score(item)
        if day is None or day["day"] in known:
            continue
        known.add(day["day"])
        added.append(day)
    if not added:
        return 0
    added.sort(key=lambda d: d["day"])
    for day in added:
        session.add(
            SecureScoreDay(
                tenant_id=tenant.id,
                day=day["day"],
                current_score=day["current"],
                max_score=day["max"],
                controls=day["controls"],
            )
        )
    session.flush()
    ledger.append(
        session,
        entry_type="secure_score.recorded",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "days": len(added),
            "from": added[0]["day"],
            "to": added[-1]["day"],
            "daysSha256": canonical_sha(added),
            "collectedAt": _taken(raw).isoformat(),
        },
    )
    session.commit()
    return len(added)


def canonical_sha(value: Any) -> str:
    import hashlib

    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def day_view(day: SecureScoreDay) -> dict[str, Any]:
    return {
        "day": day.day,
        "current": day.current_score,
        "max": day.max_score,
        "controls": list(day.controls or []),
    }
