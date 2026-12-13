"""Authentication methods policy and Microsoft Secure Score (v5 M2). Read-only."""

from __future__ import annotations

import uuid
from itertools import pairwise
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.posture import (
    MIGRATION_WORDS,
    diff_methods,
    render_method,
    score_changes,
    score_text,
)
from adjudicator.posture_store import auth_content, auth_snapshots, day_view, score_days
from adjudicator.schemas import (
    AuthMethodRead,
    AuthMethodsChange,
    PostureOverview,
    SecureScoreDayRead,
    TenantRead,
)

router = APIRouter(prefix="/api/posture", tags=["Authentication and Secure Score"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("", response_model=PostureOverview)
def overview(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> PostureOverview:
    """The latest authentication methods, their changes, and Secure Score history."""
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return PostureOverview(
            tenant=None,
            methods_taken_at=None,
            migration=None,
            methods=[],
            method_changes=[],
            score=None,
            days=[],
            score_changes=[],
        )
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    data_dir = get_settings().data_dir
    snapshots = auth_snapshots(session, tenant)
    documents = [auth_content(session, data_dir, s) for s in snapshots]
    methods = documents[0]["methods"] if documents else []
    changes = [
        AuthMethodsChange(at=newer.taken_at, lines=lines)
        for (newer, new_doc), (_older, old_doc) in pairwise(zip(snapshots, documents, strict=True))
        if (lines := diff_methods(old_doc, new_doc))
    ]
    days = [day_view(d) for d in score_days(session, tenant)]
    return PostureOverview(
        tenant=TenantRead.model_validate(tenant),
        methods_taken_at=snapshots[0].taken_at if snapshots else None,
        migration=(
            MIGRATION_WORDS.get(documents[0]["migration"], documents[0]["migration"])
            if documents
            else None
        ),
        methods=[
            AuthMethodRead(
                name=m["name"],
                enabled=m["state"] == "enabled",
                weak=m["weak"],
                text=render_method(m),
            )
            for m in methods
        ],
        method_changes=changes,
        score=score_text(days[-1]["current"], days[-1]["max"]) if days else None,
        days=[SecureScoreDayRead(day=d["day"], current=d["current"], max=d["max"]) for d in days],
        score_changes=list(reversed(score_changes(days))),
    )
