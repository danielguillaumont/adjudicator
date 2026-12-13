"""Conditional Access snapshots and changes (v5 M1). Read-only."""

from __future__ import annotations

import uuid
from itertools import pairwise
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from adjudicator.ca_store import content, snapshots, view
from adjudicator.conditional_access import diff
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.models import CaSnapshot
from adjudicator.schemas import CaChange, CaOverview, CaPolicyRead, CaSnapshotRead, TenantRead

router = APIRouter(prefix="/api/ca", tags=["Conditional Access"])
SessionDep = Annotated[Session, Depends(get_session)]
MAX_CHANGE_SNAPSHOTS = 50


def _summary(snapshot: CaSnapshot) -> CaSnapshotRead:
    return CaSnapshotRead(
        id=str(snapshot.id),
        taken_at=snapshot.taken_at,
        policy_count=snapshot.policy_count,
        missing=[str(m.get("section")) for m in snapshot.missing or [] if isinstance(m, dict)],
    )


@router.get("", response_model=CaOverview)
def overview(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    snapshot_id: Annotated[uuid.UUID | None, Query(alias="snapshotId")] = None,
) -> CaOverview:
    """Policies in plain English (latest snapshot, or the one asked for) and every change."""
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return CaOverview(tenant=None, snapshots=[], current=None, policies=[], changes=[])
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    data_dir = get_settings().data_dir
    found = snapshots(session, tenant)
    if not found:
        return CaOverview(
            tenant=TenantRead.model_validate(tenant),
            snapshots=[],
            current=None,
            policies=[],
            changes=[],
        )
    current = found[0]
    if snapshot_id is not None:
        match = [s for s in found if s.id == snapshot_id]
        if not match:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such Conditional Access snapshot.")
        current = match[0]
    documents: dict[uuid.UUID, dict[str, Any]] = {}

    def doc(snapshot: CaSnapshot) -> dict[str, Any]:
        if snapshot.id not in documents:
            documents[snapshot.id] = content(session, data_dir, snapshot)
        return documents[snapshot.id]

    changes: list[CaChange] = []
    recent = found[:MAX_CHANGE_SNAPSHOTS]
    for newer, older in pairwise(recent):
        for change in diff(doc(older)["policies"], doc(newer)["policies"]):
            changes.append(
                CaChange(
                    at=newer.taken_at,
                    snapshot_id=str(newer.id),
                    kind=change["kind"],
                    policy=change["name"],
                    lines=change["lines"],
                )
            )
    return CaOverview(
        tenant=TenantRead.model_validate(tenant),
        snapshots=[_summary(s) for s in found],
        current=_summary(current),
        policies=[CaPolicyRead.model_validate(p) for p in view(doc(current))],
        changes=changes,
    )
