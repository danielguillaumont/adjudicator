"""Tenants and collection runs: list, detail and upload."""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Annotated, Any, Literal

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
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.importer import ImportRefused, import_run
from adjudicator.models import CheckResult, CollectionRun, Tenant
from adjudicator.parsers.common import MAX_UPLOAD_BYTES, ParseError
from adjudicator.schemas import ImportResponse, RunDetail, RunResultRow, RunSummary, TenantRead
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api", tags=["Runs"])
SessionDep = Annotated[Session, Depends(get_session)]
UploadTool = Literal["scubagear", "maester"]

_RUN_FIELDS = (
    "id",
    "tenant_id",
    "tool",
    "tool_version",
    "executed_at",
    "imported_at",
    "artifact_sha256",
    "parser_version",
)
_RESULT_FIELDS = (
    "id",
    "run_id",
    "check_ref",
    "outcome",
    "severity",
    "details_redacted",
    "original_outcome",
    "override",
    "override_note_redacted",
    "attributes",
)


def _summaries(session: Session, runs: list[CollectionRun]) -> list[RunSummary]:
    ids = [run.id for run in runs]
    counts: dict[uuid.UUID, Counter[str]] = {run_id: Counter() for run_id in ids}
    if ids:
        rows = session.execute(
            select(CheckResult.run_id, CheckResult.outcome, func.count())
            .where(CheckResult.run_id.in_(ids))
            .group_by(CheckResult.run_id, CheckResult.outcome)
        )
        for run_id, outcome, count in rows:
            counts[run_id][outcome] = count
    summaries = []
    for run in runs:
        fields: dict[str, Any] = {name: getattr(run, name) for name in _RUN_FIELDS}
        fields.update(
            tenant_name=run.tenant.display_name,
            result_count=sum(counts[run.id].values()),
            outcome_counts=dict(counts[run.id]),
        )
        summaries.append(RunSummary.model_validate(fields))
    return summaries


@router.get("/tenants", response_model=list[TenantRead])
def list_tenants(session: SessionDep) -> list[Tenant]:
    return list(session.scalars(select(Tenant).order_by(Tenant.display_name)))


@router.get("/runs", response_model=list[RunSummary])
def list_runs(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    tool: Annotated[UploadTool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[RunSummary]:
    query = select(CollectionRun).options(selectinload(CollectionRun.tenant))
    if tenant_id is not None:
        query = query.where(CollectionRun.tenant_id == tenant_id)
    if tool is not None:
        query = query.where(CollectionRun.tool == tool)
    runs = list(session.scalars(query.order_by(CollectionRun.executed_at.desc()).limit(limit)))
    return _summaries(session, runs)


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: uuid.UUID, session: SessionDep) -> RunDetail:
    run = session.scalar(
        select(CollectionRun)
        .where(CollectionRun.id == run_id)
        .options(
            selectinload(CollectionRun.tenant),
            selectinload(CollectionRun.results).selectinload(CheckResult.check),
        )
    )
    if run is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That run doesn't exist. Go back to the run list."
        )
    (summary,) = _summaries(session, [run])
    rows = [
        RunResultRow.model_validate(
            {
                **{name: getattr(r, name) for name in _RESULT_FIELDS},
                "title": r.check.title,
                "help_url": r.check.help_url,
            }
        )
        for r in sorted(run.results, key=lambda r: r.check_ref)
    ]
    return RunDetail.model_validate({**summary.model_dump(), "results": rows})


async def _read_capped(upload: UploadFile) -> bytes:
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB. "
            "Upload only the JSON results file.",
        )
    return data


@router.post("/runs", response_model=ImportResponse, status_code=status.HTTP_201_CREATED)
async def upload_run(
    response: Response,
    session: SessionDep,
    tool: Annotated[UploadTool, Form()],
    file: Annotated[UploadFile, File()],
    tenant_id: Annotated[uuid.UUID | None, Form(alias="tenantId")] = None,
    client: Annotated[str, Header(alias=CLIENT_HEADER)] = "unknown",
) -> ImportResponse:
    data = await _read_capped(file)
    try:
        outcome = import_run(
            session,
            tool=tool,
            data=data,
            data_dir=get_settings().data_dir,
            tenant_id=tenant_id,
            actor=actor_for(client),
        )
    except ParseError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except ImportRefused as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    if not outcome.created:
        response.status_code = status.HTTP_200_OK
    (summary,) = _summaries(session, [outcome.run])
    return ImportResponse(
        created=outcome.created,
        tenant_created=outcome.tenant_created,
        message=outcome.message,
        run=summary,
    )
