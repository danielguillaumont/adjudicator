"""Portfolio: every tenant on one screen."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.database import get_session
from adjudicator.models import Framework
from adjudicator.portfolio import QUIET_DAYS, build_portfolio
from adjudicator.schemas import (
    Portfolio,
    PortfolioFramework,
    PortfolioRow,
    PortfolioSource,
    TenantRead,
)

router = APIRouter(prefix="/api", tags=["Portfolio"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/portfolio", response_model=Portfolio)
def portfolio(session: SessionDep) -> Portfolio:
    """One row per tenant: statuses per framework, source ages, drift and access, worst first."""
    now = datetime.now(UTC)
    rows = build_portfolio(session, now)
    frameworks = list(session.scalars(select(Framework).order_by(Framework.name)))
    return Portfolio(
        at=now,
        quiet_days=QUIET_DAYS,
        frameworks=[PortfolioFramework(key=f.key, name=f.name) for f in frameworks],
        tenants=[
            PortfolioRow(
                tenant=TenantRead.model_validate(row.tenant),
                frameworks=row.frameworks,
                sources=[
                    PortfolioSource(tool=s.tool, last_run_at=s.last_run_at, quiet=s.quiet)
                    for s in row.sources
                ],
                active_drift=row.active_drift,
                privileged_unreviewed=row.privileged_unreviewed,
                access_summary=row.access_summary,
                last_writ_at=row.last_writ_at,
                attention=row.attention,
            )
            for row in rows
        ],
    )
