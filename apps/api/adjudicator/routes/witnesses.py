"""Witness agreement: the disagreement report across tenants (screen and CSV)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import witnesses
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import LatestResult
from adjudicator.models import Tenant
from adjudicator.schemas import (
    DisagreementReport,
    TenantDisagreementRow,
    TenantRead,
    WitnessCheck,
)
from adjudicator.status import CheckEvidence
from adjudicator.witness_report import default_freshness, disagreements, to_csv

router = APIRouter(prefix="/api/witnesses", tags=["Witness agreement"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/disagreements", response_model=DisagreementReport)
def disagreement_report(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    output: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
    at: Annotated[datetime | None, Query(description="A past moment (UTC); default now.")] = None,
) -> DisagreementReport | Response:
    """Every witness group whose fresh results disagree, for one tenant or all of them."""
    query = select(Tenant).order_by(Tenant.display_name)
    if tenant_id is not None:
        query = query.where(Tenant.id == tenant_id)
    tenants = list(session.scalars(query))
    if tenant_id is not None and not tenants:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That tenant doesn't exist.")
    current = datetime.now(UTC)
    now = min(at if at.tzinfo else at.replace(tzinfo=UTC), current) if at else current
    freshness = default_freshness(session)
    rows = disagreements(session, tenants, now, freshness)
    if output == "csv":
        name = f"adjudicator-disagreements-{now.strftime('%Y%m%d')}.csv"
        return Response(
            to_csv(rows),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    def checks(
        row_latest: dict[str, LatestResult], items: tuple[CheckEvidence, ...]
    ) -> list[WitnessCheck]:
        out = []
        for e in items:
            found = row_latest.get(e.check_ref)
            out.append(
                WitnessCheck(
                    check_ref=e.check_ref,
                    title=found.result.check.title if found and found.result.check else e.check_ref,
                    outcome=e.outcome,
                    executed_at=e.executed_at,
                    run_id=found.run.id if found else None,
                    fresh=True,
                    mapped=False,
                    group=None,
                )
            )
        return out

    catalog = witnesses.load(get_settings().catalog_dir)
    return DisagreementReport(
        at=now,
        freshness_days=freshness,
        groups=len(catalog.groups),
        rows=[
            TenantDisagreementRow(
                tenant=TenantRead.model_validate(r.tenant),
                group=r.disagreement.group.key,
                title=r.disagreement.group.title,
                note=r.disagreement.group.note,
                failing=checks(r.latest, r.disagreement.failing),
                passing=checks(r.latest, r.disagreement.passing),
            )
            for r in rows
        ],
    )
