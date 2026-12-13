"""Microsoft TCM configuration drift: the durable record. Read-only, redacted."""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.models import ConfigDrift, TcmMonitor
from adjudicator.schemas import ConfigDriftList, ConfigDriftRead, TcmMonitorRead, TenantRead

router = APIRouter(prefix="/api/tcm", tags=["Configuration drift"])
SessionDep = Annotated[Session, Depends(get_session)]
DriftStatus = Literal["active", "fixed", "gone"]
_ORDER = {"active": 0, "gone": 1, "fixed": 2}


@router.get("/drifts", response_model=ConfigDriftList)
def drifts(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    drift_status: Annotated[DriftStatus | None, Query(alias="status")] = None,
) -> ConfigDriftList:
    """Every configuration drift Microsoft TCM reported for the tenant, kept for good."""
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return ConfigDriftList(tenant=None, monitors=[], drifts=[], counts={})
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    monitors = list(
        session.scalars(
            select(TcmMonitor)
            .where(TcmMonitor.tenant_id == tenant.id)
            .order_by(TcmMonitor.display_name)
        )
    )
    names = {m.monitor_uid: m.display_name for m in monitors}
    rows = list(session.scalars(select(ConfigDrift).where(ConfigDrift.tenant_id == tenant.id)))
    counts = Counter(r.status for r in rows)
    if drift_status is not None:
        rows = [r for r in rows if r.status == drift_status]
    rows.sort(key=lambda r: (_ORDER[r.status], -r.first_seen_at.timestamp()))
    out = []
    for row in rows:
        item = ConfigDriftRead.model_validate(row)
        item.monitor_name = names.get(row.monitor_uid)
        out.append(item)
    return ConfigDriftList(
        tenant=TenantRead.model_validate(tenant),
        monitors=[TcmMonitorRead.model_validate(m) for m in monitors],
        drifts=out,
        counts={k: counts.get(k, 0) for k in ("active", "gone", "fixed")},
    )
