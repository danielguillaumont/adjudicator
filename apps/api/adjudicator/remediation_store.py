"""Excommunication (approved revocations): plans, scripts and verification, with the ledger.

The pure rules live in ``remediation``. This module reads the database and the
latest raw snapshot, and records every state change in the ledger.

- **Planning** happens when a review is completed: one remediation per revoke
  decision. It is re-planned (guardrails re-checked against the latest
  snapshot and settings) every time a script is generated or a dry run made.
- **Raw identifiers** (object and assignment IDs) are read from the latest raw
  snapshot when needed. They are never stored in these rows, never returned by
  the API, and appear only in a script the owner explicitly asks for.
- **Verification:** each snapshot stored after a revocation was planned or
  carried out settles it: the grant gone is *verified*, still there is *not
  observed*.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from adjudicator import ledger
from adjudicator.artifacts import read_blob
from adjudicator.identity import normalise
from adjudicator.models import (
    AccessGrant,
    AccessSettings,
    Artifact,
    IdentitySnapshot,
    LedgerEntry,
    Remediation,
    ReviewCampaign,
    ReviewItem,
    Tenant,
)
from adjudicator.redaction import token
from adjudicator.remediation import (
    ACTION_LABELS,
    STATE_LABELS,
    Guard,
    LatestGrant,
    PlannedRevocation,
    RevokeItem,
    plan,
    plan_hash,
    render_script,
    verification,
)

# A dry run is good for this long, and only for the exact plan it checked.
DRY_RUN_VALID_FOR: Final = timedelta(hours=24)
# Where a later snapshot can still move a remediation.
_SETTLEABLE: Final = frozenset({"planned", "executed", "not_observed", "failed", "blocked"})
_REPLANNABLE: Final = frozenset({"planned", "not_observed", "blocked"})


class RemediationProblem(ValueError):
    """Something the owner can fix; the message says what."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _now(now: datetime | None) -> datetime:
    return _aware(now) if now else datetime.now(UTC)


# ------------------------------------------------------------------ reading


def revoke_items(campaign: ReviewCampaign) -> list[ReviewItem]:
    return [i for i in campaign.items if i.decision == "revoke"]


def _revoke_item(item: ReviewItem) -> RevokeItem:
    return RevokeItem(
        item_id=str(item.id),
        fingerprint=item.grant_fingerprint,
        principal_object_id=item.principal_object_id,
        principal_label=item.principal_label,
        resource_name=item.resource_name,
        resource_key=item.resource_key,
        assignment_type=item.assignment_type,
        decided_by=item.decided_by or "",
        decided_at=_aware(item.decided_at) if item.decided_at else None,
        justification=item.justification or "",
    )


def latest_snapshot(session: Session, tenant: Tenant) -> IdentitySnapshot | None:
    return session.scalar(
        select(IdentitySnapshot)
        .where(IdentitySnapshot.tenant_id == tenant.id)
        .order_by(IdentitySnapshot.taken_at.desc())
        .limit(1)
    )


def latest_grants(
    session: Session, data_dir: Path, tenant: Tenant
) -> tuple[IdentitySnapshot, dict[str, LatestGrant]]:
    """The latest snapshot's grants with their locators, from its raw artifact."""
    snapshot = latest_snapshot(session, tenant)
    if snapshot is None:
        raise RemediationProblem(
            "There is no identity snapshot to plan from. Take one with adj collect identity."
        )
    artifact = session.get(Artifact, snapshot.artifact_sha256)
    if artifact is None:  # pragma: no cover - artifacts are never deleted
        raise RemediationProblem("The latest snapshot's raw file is missing.")
    normalised = normalise(json.loads(read_blob(data_dir, artifact)), tenant.redaction_salt)
    principals = {p.object_id: p for p in normalised.principals}
    out: dict[str, LatestGrant] = {}
    for g in normalised.grants:
        principal = principals[g.principal_object_id]
        out[g.fingerprint] = LatestGrant(
            fingerprint=g.fingerprint,
            principal_object_id=g.principal_object_id,
            principal_kind=principal.kind,
            principal_enabled=principal.enabled,
            resource_key=g.resource_key,
            assignment_type=g.assignment_type,
            locator=normalised.locators.get(g.fingerprint, {}),
        )
    return snapshot, out


def guard_for(session: Session, tenant: Tenant, operator_object_id: str | None = None) -> Guard:
    settings = session.get(AccessSettings, tenant.id)
    break_glass = frozenset(str(x) for x in (settings.break_glass_object_ids if settings else []))
    return Guard(break_glass=break_glass, operator_object_id=operator_object_id)


def remediations(session: Session, campaign: ReviewCampaign) -> list[Remediation]:
    return list(
        session.scalars(
            select(Remediation)
            .where(Remediation.campaign_id == campaign.id)
            .options(selectinload(Remediation.item))
            .order_by(Remediation.position)
        )
    )


# ------------------------------------------------------------------ planning


def _row_payload(row: Remediation) -> dict[str, Any]:
    return {
        "remediationId": str(row.id),
        "itemId": str(row.review_item_id),
        "principal": row.item.principal_key,
        "resource": row.item.resource_name,
        "assignmentType": row.item.assignment_type,
        "state": row.state,
        "action": row.action,
        "blockedReason": row.blocked_reason,
    }


@dataclass(frozen=True)
class Plan:
    snapshot: IdentitySnapshot
    planned: list[PlannedRevocation]
    rows: list[Remediation]

    @property
    def hash(self) -> str:
        return plan_hash(self.planned)

    @property
    def runnable(self) -> list[tuple[Remediation, PlannedRevocation]]:
        return [(r, p) for r, p in zip(self.rows, self.planned, strict=True) if p.runnable]


def make_plan(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data_dir: Path,
    actor: str,
    operator_object_id: str | None = None,
    now: datetime | None = None,
) -> Plan:
    """Plan (or re-plan) every open revocation against the latest snapshot and settings.

    Rows that are verified, carried out or failed keep their state. Changes to
    the others are ledgered as one ``remediation.planned`` entry. Not committed.
    """
    if campaign.status != "completed":
        raise RemediationProblem(
            "Revocations are planned when the review is completed. Complete it first."
        )
    when = _now(now)
    snapshot, latest = latest_grants(session, data_dir, tenant)
    rows = {r.review_item_id: r for r in remediations(session, campaign)}
    items = revoke_items(campaign)
    new_rows: list[Remediation] = []
    for item in items:
        if item.id not in rows:
            row = Remediation(
                tenant_id=tenant.id,
                campaign_id=campaign.id,
                review_item_id=item.id,
                position=item.position,
                state="planned",
                created_at=when,
                updated_at=when,
            )
            row.item = item
            session.add(row)
            rows[item.id] = row
            new_rows.append(row)
    ordered = [rows[i.id] for i in items]
    # One plan over every revocation, so the Global Administrator guardrail sees
    # removals already carried out as well as the ones still to do.
    planned = plan(
        [_revoke_item(r.item) for r in ordered],
        latest,
        guard_for(session, tenant, operator_object_id),
    )
    changed: list[Remediation] = []
    planned_all: list[PlannedRevocation] = []
    for row, p in zip(ordered, planned, strict=True):
        if row.state not in _REPLANNABLE:
            planned_all.append(PlannedRevocation(p.item, None, _settled(row)))
            continue
        planned_all.append(p)
        state = row.state
        if p.blocked:
            state = "blocked"
        elif state == "blocked":
            state = "planned"
        action = p.target.action if p.target else None
        if (state, action, p.blocked) != (row.state, row.action, row.blocked_reason):
            row.state, row.action, row.blocked_reason = state, action, p.blocked
            row.updated_at = when
            changed.append(row)
    session.flush()
    touched = [r for r in ordered if r in changed or r in new_rows]
    if touched:
        ledger.append(
            session,
            entry_type="remediation.planned",
            tenant_id=tenant.id,
            actor=actor,
            data_dir=data_dir,
            payload={
                "campaignId": str(campaign.id),
                "snapshotId": str(snapshot.id),
                "items": [_row_payload(r) for r in touched],
            },
        )
    return Plan(snapshot, planned_all, ordered)


def _settled(row: Remediation) -> str:
    """Why a row no longer goes into a script or execution."""
    match row.state:
        case "verified":
            return "Already verified as revoked."
        case "executed":
            return "Already carried out; waiting for the next snapshot to verify it."
        case _:
            return "This revocation failed; check it in the Microsoft Entra admin center."


def plan_on_completion(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data_dir: Path,
    actor: str,
    now: datetime | None = None,
) -> None:
    """Called when a review is completed: plan, then settle against any newer snapshot."""
    if not revoke_items(campaign):
        return
    plan_result = make_plan(
        session, tenant=tenant, campaign=campaign, data_dir=data_dir, actor=actor, now=now
    )
    settle(session, tenant=tenant, snapshot=plan_result.snapshot, data_dir=data_dir, actor=actor)


# --------------------------------------------------------------- verification


def _reference(row: Remediation, campaign: ReviewCampaign) -> datetime:
    """A snapshot must be newer than this to say anything about the revocation."""
    if row.executed_at:
        return _aware(row.executed_at)
    return _aware(campaign.completed_at or row.created_at)


def settle(
    session: Session,
    *,
    tenant: Tenant,
    snapshot: IdentitySnapshot,
    data_dir: Path,
    actor: str,
) -> int:
    """Check open revocations against a snapshot. Returns how many changed state. Not committed."""
    rows = list(
        session.scalars(
            select(Remediation)
            .where(Remediation.tenant_id == tenant.id, Remediation.state.in_(_SETTLEABLE))
            .options(selectinload(Remediation.item))
            .order_by(Remediation.campaign_id, Remediation.position)
        )
    )
    if not rows:
        return 0
    taken = _aware(snapshot.taken_at)
    present = set(
        session.scalars(
            select(AccessGrant.grant_fingerprint).where(AccessGrant.snapshot_id == snapshot.id)
        )
    )
    campaigns: dict[uuid.UUID, ReviewCampaign] = {}
    changed = 0
    for row in rows:
        campaign = campaigns.setdefault(
            row.campaign_id,
            session.get(ReviewCampaign, row.campaign_id),  # type: ignore[arg-type]
        )
        if taken <= _reference(row, campaign):
            continue
        if row.checked_at and taken <= _aware(row.checked_at):
            continue
        is_present = row.item.grant_fingerprint in present
        state: str = verification(is_present)
        if is_present and row.state in ("blocked", "failed"):
            state = row.state  # still to be done by hand; nothing new to report
        row.checked_snapshot_id = snapshot.id
        row.checked_at = taken
        if state == row.state:
            continue
        row.state = state
        row.updated_at = datetime.now(UTC)
        changed += 1
        session.flush()
        ledger.append(
            session,
            entry_type=f"remediation.{state}",
            tenant_id=tenant.id,
            actor=actor,
            data_dir=data_dir,
            payload={
                "campaignId": str(row.campaign_id),
                "snapshotId": str(snapshot.id),
                "snapshotTakenAt": taken.isoformat(),
                **_row_payload(row),
            },
        )
    session.flush()
    return changed


# -------------------------------------------------------------------- script


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "review"


def generate_script(
    session: Session,
    *,
    tenant: Tenant,
    campaign: ReviewCampaign,
    data_dir: Path,
    actor: str,
    now: datetime | None = None,
) -> tuple[str, str]:
    """The PowerShell script for the open revocations, and a file name. Commits.

    The script holds raw object IDs so it can run; only its hash is ledgered.
    """
    when = _now(now)
    result = make_plan(
        session, tenant=tenant, campaign=campaign, data_dir=data_dir, actor=actor, now=when
    )
    text = render_script(
        result.planned,
        campaign_name=campaign.name,
        tenant_name=tenant.display_name,
        tenant_guid=tenant.tenant_guid or "",
        tenant_domain=tenant.primary_domain or "",
        completed_at=_aware(campaign.completed_at) if campaign.completed_at else None,
        generated_at=when,
    )
    counts = Counter(
        "runnable" if p.runnable else "gone" if p.gone else "notIncluded" for p in result.planned
    )
    ledger.append(
        session,
        entry_type="remediation.script_generated",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "campaignId": str(campaign.id),
            "snapshotId": str(result.snapshot.id),
            "scriptSha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "planSha256": result.hash,
            "items": len(result.planned),
            "inScript": counts["runnable"],
            "alreadyGone": counts["gone"],
            "notIncluded": counts["notIncluded"],
        },
    )
    session.commit()
    return text, f"excommunication-{_slug(campaign.name)}.ps1"


# ---------------------------------------------------------------------- views


def remediation_view(
    session: Session, tenant: Tenant, campaign: ReviewCampaign, *, direct_enabled: bool
) -> dict[str, Any]:
    """What became of each revoke decision. Tokens and labels only, no raw IDs."""
    rows = remediations(session, campaign)
    snapshots = {
        s.id: s
        for s in session.scalars(
            select(IdentitySnapshot).where(
                IdentitySnapshot.id.in_(
                    {r.checked_snapshot_id for r in rows if r.checked_snapshot_id}
                )
            )
        )
    }
    items = []
    for row in rows:
        checked = snapshots.get(row.checked_snapshot_id) if row.checked_snapshot_id else None
        items.append(
            {
                "id": str(row.id),
                "itemId": str(row.review_item_id),
                "principal": {
                    "key": row.item.principal_key,
                    "label": row.item.principal_label,
                    "kind": row.item.principal_kind,
                },
                "resource": {"name": row.item.resource_name, "privileged": row.item.privileged},
                "assignmentType": row.item.assignment_type,
                "state": row.state,
                "stateLabel": STATE_LABELS[row.state],
                "action": ACTION_LABELS.get(row.action or ""),
                "blockedReason": row.blocked_reason,
                "error": row.error,
                "mode": row.mode,
                "executedAt": row.executed_at,
                "checkedAt": checked.taken_at if checked else None,
            }
        )
    counts = Counter(r.state for r in rows)
    return {
        "campaignId": str(campaign.id),
        "items": items,
        "counts": {state: counts.get(state, 0) for state in STATE_LABELS},
        "open": sum(1 for r in rows if r.state in ("planned", "not_observed")),
        "directExecutionEnabled": direct_enabled,
    }


def last_dry_run(session: Session, tenant: Tenant, campaign: ReviewCampaign) -> LedgerEntry | None:
    """The newest dry-run ledger entry for this campaign."""
    rows = session.scalars(
        select(LedgerEntry)
        .where(
            LedgerEntry.tenant_id == tenant.id,
            LedgerEntry.entry_type == "remediation.dry_run",
        )
        .order_by(LedgerEntry.seq.desc())
    )
    for row in rows:
        if row.payload.get("campaignId") == str(campaign.id):
            return row
    return None


def operator_token(object_id: str, tenant: Tenant) -> str:
    return token("id", object_id, tenant.redaction_salt)


def revoke_summary(rows: Sequence[Remediation]) -> dict[str, int]:
    counts = Counter(r.state for r in rows)
    return {state: counts.get(state, 0) for state in STATE_LABELS}
