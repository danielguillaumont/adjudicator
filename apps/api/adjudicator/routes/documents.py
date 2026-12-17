"""Policy documents with review cadences (v5 M4). Writes are ledgered."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from adjudicator import documents_store
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.documents import DocumentProblem, parse_cadence
from adjudicator.models import Tenant, utcnow
from adjudicator.schemas import (
    DocumentCreate,
    DocumentRead,
    DocumentReviewCreate,
    DocumentsOverview,
    DocumentWriteResponse,
    TenantRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api/documents", tags=["Policy documents"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return utcnow()
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _tenant(session: Session, tenant_id: uuid.UUID | None) -> Tenant:
    try:
        return resolve_tenant(session, tenant_id)
    except NotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.get("", response_model=DocumentsOverview)
def overview(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    at: Annotated[datetime | None, Query(description="Point in time (UTC).")] = None,
) -> DocumentsOverview:
    """Every policy document, overdue first, with its reviews and controls."""
    when = _utc(at)
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return DocumentsOverview(tenant=None, at=when, documents=[])
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    rows = documents_store.overview(session, tenant, when)
    return DocumentsOverview(
        tenant=TenantRead.model_validate(tenant),
        at=when,
        documents=[DocumentRead.model_validate(r) for r in rows],
    )


@router.post("", response_model=DocumentWriteResponse, status_code=status.HTTP_201_CREATED)
def create(body: DocumentCreate, session: SessionDep, client: ClientDep) -> DocumentWriteResponse:
    tenant = _tenant(session, body.tenant_id)
    try:
        document = documents_store.register(
            session,
            tenant=tenant,
            title=body.title,
            owner=body.owner,
            location=body.location,
            review_every_days=parse_cadence(body.review_every),
            version=body.version,
            last_reviewed_at=_utc(body.last_reviewed_at),
            controls=[(c.framework, c.ref) for c in body.controls],
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except DocumentProblem as error:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return DocumentWriteResponse(
        message=f"“{document.title}” added and recorded in the ledger.",
        document=DocumentRead.model_validate(documents_store.view(document, utcnow())),
    )


@router.post("/{document_id}/reviews", response_model=DocumentWriteResponse)
def review(
    document_id: uuid.UUID, body: DocumentReviewCreate, session: SessionDep, client: ClientDep
) -> DocumentWriteResponse:
    tenant = _tenant(session, body.tenant_id)
    try:
        document = documents_store.get_document(session, tenant, document_id)
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    try:
        documents_store.record_review(
            session,
            document,
            reviewer=body.reviewer,
            version=body.version,
            note=body.note,
            reviewed_at=_utc(body.reviewed_at) if body.reviewed_at else None,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except DocumentProblem as error:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return DocumentWriteResponse(
        message=f"Review of “{document.title}” recorded in the ledger.",
        document=DocumentRead.model_validate(documents_store.view(document, utcnow())),
    )
