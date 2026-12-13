"""Keep Microsoft TCM drifts and monitors after Microsoft deletes them.

Called by the importer for every new TCM run, inside the import's transaction. Microsoft
deletes a fixed drift 30 days after it is resolved and wipes a monitor's drifts when its
baseline changes; this keeps a durable, redacted record of each drift (first and last
seen, resolved) and ledgers every change of state (docs/adr/0019-tcm-collector.md):

- ``tcm.drift_opened``: a drift is reported active (new, or active again after a fix);
- ``tcm.drift_resolved``: Microsoft reports it fixed;
- ``tcm.drift_gone``: an active drift stops being reported without being fixed;
- ``tcm.baseline_changed``: a monitor's baseline content changed.

A collection older than the tenant's latest TCM run (an out-of-order import) is stored as
a run, but doesn't move these records backwards.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.models import CollectionRun, ConfigDrift, TcmMonitor, Tenant
from adjudicator.parsers.common import ParseError, parse_timestamp, text_field
from adjudicator.parsers.tcm import resource_type
from adjudicator.redaction import redact, redact_value

MAX_DRIFTS: Final = 20_000


@dataclass(frozen=True)
class TcmChanges:
    opened: int = 0
    resolved: int = 0
    gone: int = 0
    baselines_changed: int = 0
    skipped_out_of_order: bool = False


def baseline_fingerprint(baseline: object) -> str | None:
    """SHA-256 of a baseline's resources and parameters (order-independent JSON)."""
    if not isinstance(baseline, dict):
        return None
    content = {"resources": baseline.get("resources"), "parameters": baseline.get("parameters")}
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _reported(value: object) -> datetime | None:
    try:
        return parse_timestamp(value, field_name="firstReportedDateTime")
    except ParseError:
        return None


def record_collection(
    session: Session,
    *,
    tenant: Tenant,
    run: CollectionRun,
    document: dict[str, Any],
    data_dir: Path,
    actor: str,
) -> TcmChanges:
    at = run.executed_at
    newest = session.scalar(
        select(func.max(CollectionRun.executed_at)).where(
            CollectionRun.tenant_id == tenant.id,
            CollectionRun.tool == "tcm",
            CollectionRun.id != run.id,
        )
    )
    if newest is not None and at < newest:
        return TcmChanges(skipped_out_of_order=True)
    salt = tenant.redaction_salt
    baselines = _monitors(session, tenant, document, at, data_dir, actor, run)
    missing = {str(m.get("section")) for m in document.get("missing") or [] if isinstance(m, dict)}
    opened = resolved = gone = 0
    existing = {
        d.drift_uid: d
        for d in session.scalars(select(ConfigDrift).where(ConfigDrift.tenant_id == tenant.id))
    }
    seen: set[str] = set()
    for drift in (document.get("drifts") or [])[:MAX_DRIFTS]:
        if not isinstance(drift, dict):
            continue
        uid = text_field(drift.get("id"), limit=64)
        kind = resource_type(drift.get("resourceType"))
        if not uid or kind is None:
            continue
        seen.add(uid)
        status = "fixed" if str(drift.get("status") or "").lower() == "fixed" else "active"
        name = redact(text_field(drift.get("baselineResourceDisplayName"), limit=300), salt)
        instance = drift.get("resourceInstanceIdentifier")
        props = drift.get("driftedProperties")
        row = existing.get(uid)
        if row is None:
            row = ConfigDrift(
                tenant_id=tenant.id,
                drift_uid=uid,
                monitor_uid=text_field(drift.get("monitorId"), limit=64),
                resource_type=kind,
                resource_name_redacted=name[:300],
                instance_redacted={},
                properties_redacted=[],
                first_reported_at=_reported(drift.get("firstReportedDateTime")),
                first_seen_at=at,
                last_seen_at=at,
                status=status,
                resolved_at=at if status == "fixed" else None,
                last_run_id=run.id,
            )
            session.add(row)
            existing[uid] = row
            if status == "active":
                opened += 1
                _ledger(session, "tcm.drift_opened", row, run, data_dir, actor, tenant)
        else:
            before = row.status
            row.last_seen_at = at
            row.last_run_id = run.id
            row.resource_name_redacted = name[:300]
            if status == "fixed" and before == "active":
                row.status, row.resolved_at = "fixed", at
                resolved += 1
                _ledger(session, "tcm.drift_resolved", row, run, data_dir, actor, tenant)
            elif status == "active" and before != "active":
                row.status, row.resolved_at = "active", None
                opened += 1
                _ledger(session, "tcm.drift_opened", row, run, data_dir, actor, tenant)
        row.instance_redacted = redact_value(instance, salt) if isinstance(instance, dict) else {}
        row.properties_redacted = redact_value(props, salt)[:50] if isinstance(props, list) else []
    # Active drifts Microsoft stopped reporting. Only when the drift list was collected.
    if "drifts" not in missing:
        for row in existing.values():
            if row.status == "active" and row.drift_uid not in seen:
                row.status, row.resolved_at = "gone", at
                row.last_run_id = run.id
                gone += 1
                note = (
                    "the monitor's baseline changed"
                    if row.monitor_uid in baselines
                    else "it is no longer reported"
                )
                _ledger(session, "tcm.drift_gone", row, run, data_dir, actor, tenant, reason=note)
    session.flush()
    return TcmChanges(opened, resolved, gone, len(baselines))


def _monitors(
    session: Session,
    tenant: Tenant,
    document: dict[str, Any],
    at: datetime,
    data_dir: Path,
    actor: str,
    run: CollectionRun,
) -> set[str]:
    """Upsert monitors; returns the IDs of monitors whose baseline changed."""
    changed: set[str] = set()
    rows = {
        m.monitor_uid: m
        for m in session.scalars(select(TcmMonitor).where(TcmMonitor.tenant_id == tenant.id))
    }
    for monitor in document.get("monitors") or []:
        if not isinstance(monitor, dict):
            continue
        uid = text_field(monitor.get("id"), limit=64)
        if not uid:
            continue
        name = text_field(monitor.get("displayName"), limit=300) or uid
        status = "inactive" if str(monitor.get("status") or "").lower() == "inactive" else "active"
        fingerprint = baseline_fingerprint(monitor.get("baseline"))
        row = rows.get(uid)
        if row is None:
            session.add(
                TcmMonitor(
                    tenant_id=tenant.id,
                    monitor_uid=uid,
                    display_name=name,
                    status=status,
                    baseline_fingerprint=fingerprint,
                    first_seen_at=at,
                    last_seen_at=at,
                )
            )
            continue
        if fingerprint and row.baseline_fingerprint and fingerprint != row.baseline_fingerprint:
            changed.add(uid)
            ledger.append(
                session,
                entry_type="tcm.baseline_changed",
                tenant_id=tenant.id,
                actor=actor,
                data_dir=data_dir,
                payload={
                    "monitorId": uid,
                    "monitor": name,
                    "before": row.baseline_fingerprint,
                    "after": fingerprint,
                    "runId": str(run.id),
                    "at": at.isoformat(),
                },
            )
            row.baseline_changed_at = at
        if fingerprint:
            row.baseline_fingerprint = fingerprint
        row.display_name, row.status, row.last_seen_at = name, status, at
    return changed


def _ledger(
    session: Session,
    entry_type: str,
    row: ConfigDrift,
    run: CollectionRun,
    data_dir: Path,
    actor: str,
    tenant: Tenant,
    *,
    reason: str | None = None,
) -> None:
    payload: dict[str, Any] = {
        "driftId": row.drift_uid,
        "monitorId": row.monitor_uid,
        "resourceType": row.resource_type,
        "resource": row.resource_name_redacted,
        "runId": str(run.id),
        "at": run.executed_at.isoformat(),
    }
    if reason:
        payload["reason"] = reason
    ledger.append(
        session,
        entry_type=entry_type,
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload=payload,
    )
