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

from adjudicator.alerts_store import dispatch_quietly
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.drift import CHANGE_ORDER, RunOutcomes, diff_runs
from adjudicator.importer import ImportRefused, import_runs
from adjudicator.models import Check, CheckResult, CollectionRun, Tenant
from adjudicator.parsers.common import MAX_UPLOAD_BYTES, ParseError
from adjudicator.schemas import (
    ImportResponse,
    RunChangeRow,
    RunDetail,
    RunDiffResponse,
    RunResultRow,
    RunSummary,
    TenantRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api", tags=["Runs"])
SessionDep = Annotated[Session, Depends(get_session)]
UploadTool = Literal["scubagear", "maester", "prowler", "tcm", "checks"]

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
        outcomes = import_runs(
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
    created = [o for o in outcomes if o.created]
    if not created:
        response.status_code = status.HTTP_200_OK
    for outcome in created:
        dispatch_quietly(session, outcome.run.tenant, get_settings().public_url)
    summaries = _summaries(session, [o.run for o in outcomes])
    if len(outcomes) == 1:
        message = outcomes[0].message
    else:
        message = (
            f"Multi-tenant report: {len(created)} of {len(outcomes)} tenant runs imported"
            f"{'' if len(created) == len(outcomes) else ', the rest were already present'}."
        )
    return ImportResponse(
        created=bool(created),
        tenant_created=any(o.tenant_created for o in outcomes),
        message=message,
        run=summaries[0],
        runs=summaries,
    )


def _outcomes(session: Session, run: CollectionRun) -> RunOutcomes:
    rows = session.execute(
        select(CheckResult.check_ref, CheckResult.outcome).where(CheckResult.run_id == run.id)
    )
    return RunOutcomes(str(run.id), run.tool, run.executed_at, dict(rows.all()))


@router.get("/runs/{run_id}/diff", response_model=RunDiffResponse)
def diff_run(
    run_id: uuid.UUID,
    session: SessionDep,
    against: Annotated[
        uuid.UUID | None,
        Query(
            description="The run to compare with. Defaults to the previous run of the same tool."
        ),
    ] = None,
) -> RunDiffResponse:
    """What changed between two runs of the same tool and tenant (older run first)."""
    run = session.get(CollectionRun, run_id)
    if run is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That run doesn't exist. Go back to the run list."
        )
    if against is None:
        other = session.scalar(
            select(CollectionRun)
            .where(
                CollectionRun.tenant_id == run.tenant_id,
                CollectionRun.tool == run.tool,
                CollectionRun.executed_at < run.executed_at,
            )
            .order_by(CollectionRun.executed_at.desc())
            .limit(1)
        )
        if other is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "This is the first run of this tool for the tenant, "
                "so there is nothing to compare with.",
            )
    else:
        other = session.get(CollectionRun, against)
        if other is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "The run to compare with doesn't exist.")
    if other.tool != run.tool or other.tenant_id != run.tenant_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Only runs of the same tool for the same tenant can be compared.",
        )
    if other.id == run.id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick a different run to compare with."
        )
    older, newer = sorted((run, other), key=lambda r: r.executed_at)
    diff = diff_runs(_outcomes(session, older), _outcomes(session, newer))
    refs = [c.check_ref for c in diff.changes]
    titles = (
        dict(
            session.execute(
                select(Check.check_ref, Check.title).where(Check.check_ref.in_(refs))
            ).all()
        )
        if refs
        else {}
    )
    before, after = _summaries(session, [older, newer])
    changes = sorted(diff.changes, key=lambda c: (CHANGE_ORDER.index(c.kind), c.check_ref))
    return RunDiffResponse(
        before=before,
        after=after,
        changes=[
            RunChangeRow.model_validate(
                {
                    "check_ref": c.check_ref,
                    "title": titles.get(c.check_ref, c.check_ref),
                    "kind": c.kind,
                    "before": c.before,
                    "after": c.after,
                }
            )
            for c in changes
        ],
        unchanged=diff.unchanged,
        counts={kind: len(diff.of(kind)) for kind in CHANGE_ORDER},
    )
