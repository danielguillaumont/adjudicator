"""Auditor evidence request lists (v3 M6): import, answer, decide, export."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import NotFound, resolve_tenant
from adjudicator.models import RequestList, Tenant
from adjudicator.request_lists import (
    ListView,
    RequestProblem,
    add_link,
    answer,
    decide_link,
    export,
    import_list,
    lists_for,
)
from adjudicator.review_sheets import MAX_SHEET_BYTES
from adjudicator.schemas import (
    EvidenceRequestRead,
    RequestCounts,
    RequestLinkCreate,
    RequestLinkDecision,
    RequestLinkRead,
    RequestListDetail,
    RequestListIndex,
    RequestListRow,
    TenantRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api/requests", tags=["Evidence requests"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]


def _tenant(session: Session, tenant_id: uuid.UUID | None) -> Tenant:
    try:
        return resolve_tenant(session, tenant_id)
    except NotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None


def _list(session: Session, list_id: uuid.UUID) -> RequestList:
    found = session.get(RequestList, list_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That request list doesn't exist.")
    return found


def _detail(view: ListView) -> RequestListDetail:
    return RequestListDetail(
        id=view.id,
        title=view.title,
        auditor=view.auditor,
        framework=view.framework,
        source_file=view.source_file,
        source_sha256=view.source_sha256,
        created_at=view.created_at,
        at=view.at,
        counts=RequestCounts(**view.counts),
        requests=[
            EvidenceRequestRead(
                id=r.id,
                position=r.position,
                ref=r.ref,
                text=r.text,
                hint=r.hint,
                due=r.due,
                status=r.status,
                reason=r.reason,
                links=[RequestLinkRead.model_validate(link) for link in r.links],
            )
            for r in view.requests
        ],
    )


@router.get("", response_model=RequestListIndex)
def list_request_lists(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> RequestListIndex:
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return RequestListIndex(tenant=None, lists=[])
    rows = []
    for request_list in lists_for(session, tenant):
        view = answer(session, request_list)
        rows.append(
            RequestListRow(
                id=view.id,
                title=view.title,
                auditor=view.auditor,
                framework=view.framework,
                source_file=view.source_file,
                created_at=view.created_at,
                requests=len(view.requests),
                counts=RequestCounts(**view.counts),
            )
        )
    return RequestListIndex(tenant=TenantRead.model_validate(tenant), lists=rows)


@router.post("", response_model=RequestListDetail, status_code=status.HTTP_201_CREATED)
async def import_request_list(
    session: SessionDep,
    client: ClientDep,
    title: Annotated[str, Form(max_length=200)],
    file: Annotated[UploadFile, File()],
    auditor: Annotated[str | None, Form(max_length=200)] = None,
    framework: Annotated[str | None, Form(max_length=60)] = None,
    tenant_id: Annotated[uuid.UUID | None, Form(alias="tenantId")] = None,
) -> RequestListDetail:
    """Import an auditor's request list (.csv or .xlsx) and suggest links for each request."""
    tenant = _tenant(session, tenant_id)
    data = await file.read(MAX_SHEET_BYTES + 1)
    if len(data) > MAX_SHEET_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The file is larger than {MAX_SHEET_BYTES // (1024 * 1024)} MB.",
        )
    try:
        request_list = import_list(
            session,
            tenant=tenant,
            title=title,
            data=data,
            filename=file.filename or "list.csv",
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
            auditor=auditor,
            framework_key=framework or None,
        )
    except RequestProblem as error:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return _detail(answer(session, request_list))


@router.get("/{list_id}", response_model=RequestListDetail)
def request_list_detail(
    list_id: uuid.UUID,
    session: SessionDep,
    at: Annotated[datetime | None, Query(description="A past moment (UTC); default now.")] = None,
) -> RequestListDetail:
    return _detail(answer(session, _list(session, list_id), at))


@router.get("/{list_id}/export")
def export_request_list(
    list_id: uuid.UUID,
    session: SessionDep,
    fmt: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "xlsx",
) -> Response:
    """The answered list: each request's status, linked controls and documents."""
    request_list = _list(session, list_id)
    data = export(answer(session, request_list), fmt)
    stem = "".join(c if c.isalnum() else "-" for c in request_list.title.lower()).strip("-")
    media = (
        "text/csv; charset=utf-8"
        if fmt == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="answered-{stem[:60] or "list"}.{fmt}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/{list_id}/links/{link_id}/decision", response_model=RequestListDetail)
def decide_request_link(
    list_id: uuid.UUID,
    link_id: uuid.UUID,
    body: RequestLinkDecision,
    session: SessionDep,
    client: ClientDep,
) -> RequestListDetail:
    request_list = _list(session, list_id)
    tenant = _tenant(session, request_list.tenant_id)
    try:
        link = decide_link(
            session,
            link_id,
            tenant=tenant,
            decision=body.decision,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That link doesn't exist.") from None
    except RequestProblem as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    if link.request.list_id != request_list.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That link isn't in this list.")
    return _detail(answer(session, request_list))


@router.post(
    "/{list_id}/requests/{request_id}/links",
    response_model=RequestListDetail,
    status_code=status.HTTP_201_CREATED,
)
def link_request(
    list_id: uuid.UUID,
    request_id: uuid.UUID,
    body: RequestLinkCreate,
    session: SessionDep,
    client: ClientDep,
) -> RequestListDetail:
    request_list = _list(session, list_id)
    if not any(str(r.id) == str(request_id) for r in request_list.requests):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That request isn't in this list.")
    tenant = _tenant(session, request_list.tenant_id)
    try:
        add_link(
            session,
            request_id,
            tenant=tenant,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
            framework_key=body.framework,
            control_ref=body.control_ref,
            evidence_id=body.evidence_id,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That request doesn't exist.") from None
    except RequestProblem as error:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return _detail(answer(session, request_list))
