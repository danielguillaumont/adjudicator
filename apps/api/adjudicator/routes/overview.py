"""Overview: tenant posture at a glance (no score)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adjudicator.campaigns import coverage
from adjudicator.database import get_session
from adjudicator.models import Control, Tenant, utcnow
from adjudicator.overview import WINDOW_DAYS, build_overview
from adjudicator.routes.dockets import exception_row
from adjudicator.schemas import (
    AccessOverview,
    DriftRow,
    FrameworkPostureRow,
    OverviewResponse,
    StaleRulingRow,
    TenantRead,
    ToolPostureRow,
)

router = APIRouter(prefix="/api", tags=["Overview"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/overview", response_model=OverviewResponse)
def overview(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    at: Annotated[
        datetime | None, Query(description="Point in time (UTC). Defaults to now.")
    ] = None,
) -> OverviewResponse:
    when = utcnow() if at is None else (at.replace(tzinfo=UTC) if at.tzinfo is None else at)
    tenants = list(session.scalars(select(Tenant).order_by(Tenant.display_name)))
    tenant_rows = [TenantRead.model_validate(t) for t in tenants]
    if tenant_id is not None:
        tenant = next((t for t in tenants if t.id == tenant_id), None)
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That tenant doesn't exist.")
    else:
        tenant = tenants[0] if tenants else None
    if tenant is None:
        return OverviewResponse(
            tenant=None,
            tenants=[],
            at=when,
            window_days=WINDOW_DAYS,
            frameworks=[],
            tools=[],
            drift=[],
            stale_rulings=[],
            exceptions=[],
        )

    data = build_overview(session, tenant, when)
    control_counts = dict(
        session.execute(
            select(Control.framework_id, func.count()).group_by(Control.framework_id)
        ).all()
    )
    return OverviewResponse(
        tenant=TenantRead.model_validate(tenant),
        tenants=tenant_rows,
        at=when,
        window_days=WINDOW_DAYS,
        frameworks=[
            FrameworkPostureRow(
                key=p.framework.key,
                name=p.framework.name,
                text_included=p.framework.text_included,
                control_count=control_counts.get(p.framework.id, 0),
                counts=p.counts,
            )
            for p in data.frameworks
        ],
        tools=[
            ToolPostureRow.model_validate(
                {
                    "tool": t.tool,
                    "latest_run_id": t.latest.id if t.latest else None,
                    "latest_executed_at": t.latest.executed_at if t.latest else None,
                    "tool_version": t.latest.tool_version if t.latest else None,
                    "outcome_counts": t.outcome_counts,
                    "window_days": t.coverage.days,
                    "days_collected": t.coverage.collected,
                    "days_unknown": t.coverage.unknown,
                }
            )
            for t in data.tools
        ],
        drift=[
            DriftRow.model_validate(
                {
                    "check_ref": e.check_ref,
                    "title": data.check_titles.get(e.check_ref, e.check_ref),
                    "tool": e.tool,
                    "before": e.before,
                    "after": e.after,
                    "regression": e.is_regression,
                    "run_id": e.run_id,
                    "executed_at": e.executed_at,
                    "previous_executed_at": e.previous_executed_at,
                }
            )
            for e in data.drift
        ],
        stale_rulings=[
            StaleRulingRow.model_validate(
                {
                    "framework": s.framework.key,
                    "framework_name": s.framework.name,
                    "control_ref": s.docket.control.ref,
                    "control_title": s.docket.control.title,
                    "decision": s.docket.ruling.ruling.decision if s.docket.ruling else "effective",
                    "reasons": [r.message for r in s.docket.ruling.state.reasons]
                    if s.docket.ruling
                    else [],
                }
            )
            for s in data.stale_rulings
        ],
        exceptions=[
            exception_row(a.exception, a.control, a.framework, a.state) for a in data.exceptions
        ],
        access=None if at is not None else _access(session, tenant, when),
    )


def _access(session: Session, tenant: Tenant, now: datetime) -> AccessOverview | None:
    """Access review coverage describes the latest snapshot, so it's shown for the present only."""
    cov = coverage(session, tenant, now)
    if cov["snapshot"] is None and cov["lastReview"] is None and not cov["openCampaigns"]:
        return None
    counts = cov["counts"] or {}
    return AccessOverview.model_validate(
        {
            "summary": cov["summary"],
            "snapshotTakenAt": cov["snapshot"]["takenAt"] if cov["snapshot"] else None,
            "lastReview": cov["lastReview"],
            "privilegedUnreviewed": counts.get("privilegedUnreviewed", 0),
            "stale": counts.get("stale", 0),
            "openCampaigns": cov["openCampaigns"],
            "overdueCampaigns": cov["overdueCampaigns"],
        }
    )
