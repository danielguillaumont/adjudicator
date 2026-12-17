"""The policy repository: syncs and drift (v5 M3). Read-only: syncing is `adj policy sync`."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.policy_store import view
from adjudicator.schemas import PolicyOverview, TenantRead

router = APIRouter(prefix="/api/policy", tags=["Policy repository"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("", response_model=PolicyOverview)
def overview(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> PolicyOverview:
    """Each sync from the policy repository (commit, author, changes) and drift since."""
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return PolicyOverview(tenant=None, managed=False, syncs=[], drift=[])
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    data = view(session, tenant, get_settings().data_dir)
    return PolicyOverview.model_validate({"tenant": TenantRead.model_validate(tenant), **data})
