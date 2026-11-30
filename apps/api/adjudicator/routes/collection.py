"""Collection: ingest tokens (owner) and the ingest endpoint (collectors).

``POST /api/ingest/runs`` is the only route an ingest token works on. It
imports into the token's tenant and answers with the run ID only.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from adjudicator.alerts_store import dispatch_quietly
from adjudicator.auth_store import (
    AuthProblem,
    create_ingest_token,
    ingest_token_for,
    list_ingest_tokens,
    revoke_ingest_token,
)
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.importer import ImportRefused, import_run
from adjudicator.models import Tenant
from adjudicator.parsers import ParseError
from adjudicator.routes.access import TenantQuery, _tenant
from adjudicator.routes.runs import UploadTool, _read_capped
from adjudicator.schemas import (
    IngestResponse,
    IngestTokenCreate,
    IngestTokenCreated,
    IngestTokenList,
    IngestTokenRead,
    TenantRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(tags=["Collection"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]


@router.get("/api/collection/tokens", response_model=IngestTokenList)
def tokens(session: SessionDep, tenant_id: TenantQuery = None) -> IngestTokenList:
    tenant = _tenant(session, tenant_id)
    return IngestTokenList(
        tenant=TenantRead.model_validate(tenant),
        tokens=[IngestTokenRead.model_validate(t) for t in list_ingest_tokens(session, tenant)],
    )


@router.post(
    "/api/collection/tokens",
    response_model=IngestTokenCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_token(
    body: IngestTokenCreate, session: SessionDep, client: ClientDep, tenant_id: TenantQuery = None
) -> IngestTokenCreated:
    tenant = _tenant(session, tenant_id)
    try:
        created = create_ingest_token(
            session,
            tenant,
            name=body.name,
            data_dir=get_settings().data_dir,
            actor=actor_for(client),
        )
    except AuthProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return IngestTokenCreated(
        token=created.token, ingest_token=IngestTokenRead.model_validate(created.row)
    )


@router.post("/api/collection/tokens/{token_id}/revoke", response_model=IngestTokenRead)
def revoke_token(
    token_id: uuid.UUID, session: SessionDep, client: ClientDep, tenant_id: TenantQuery = None
) -> IngestTokenRead:
    tenant = _tenant(session, tenant_id)
    try:
        row = revoke_ingest_token(
            session, tenant, token_id, data_dir=get_settings().data_dir, actor=actor_for(client)
        )
    except AuthProblem as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    return IngestTokenRead.model_validate(row)


_UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    "The ingest token is missing, unknown or revoked. Create one under Setup → Collection "
    "and send it as 'Authorization: Bearer <token>'.",
    headers={"WWW-Authenticate": "Bearer"},
)


@router.post("/api/ingest/runs", response_model=IngestResponse, status_code=201)
async def ingest_run(
    response: Response,
    session: SessionDep,
    tool: Annotated[UploadTool, Form()],
    file: Annotated[UploadFile, File()],
    authorization: Annotated[str | None, Header()] = None,
) -> IngestResponse:
    token = ingest_token_for(session, authorization)
    if token is None:
        session.rollback()
        raise _UNAUTHORIZED
    tenant = session.get(Tenant, token.tenant_id)
    if tenant is None:  # pragma: no cover - the foreign key prevents it
        raise _UNAUTHORIZED
    session.commit()  # last_used_at
    data = await _read_capped(file)
    settings = get_settings()
    try:
        outcome = import_run(
            session,
            tool=tool,
            data=data,
            data_dir=settings.data_dir,
            tenant_id=tenant.id,
            actor=f"collector with ingest token '{token.name}'",
        )
    except ParseError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except ImportRefused as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    if not outcome.created:
        response.status_code = status.HTTP_200_OK
    run_id = outcome.run.id
    message = outcome.message
    if outcome.created:
        dispatch_quietly(session, tenant, settings.public_url)
    return IngestResponse(created=outcome.created, run_id=run_id, message=message)
