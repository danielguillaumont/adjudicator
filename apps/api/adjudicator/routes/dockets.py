"""Dockets (a control and its evidence), rulings, exceptions and manual evidence."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from adjudicator import witnesses
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import (
    MAX_EVIDENCE_BYTES,
    ControlDocket,
    DocketProblem,
    NotFound,
    RulingView,
    add_manual_evidence,
    build_dockets,
    check_history,
    check_titles,
    create_exception,
    exception_state,
    exceptions_overview,
    framework_dockets,
    get_control,
    get_framework,
    record_ruling,
    resolve_tenant,
)
from adjudicator.history import control_timelines
from adjudicator.models import (
    Artifact,
    Control,
    ControlException,
    Framework,
    Ruling,
    Tenant,
    utcnow,
)
from adjudicator.period import PeriodProblem, parse_period
from adjudicator.schemas import (
    ControlDocketDetail,
    ControlTimelineResponse,
    DisagreementRow,
    DocketCheck,
    DocketControlRow,
    DocketSummary,
    DocketWriteResponse,
    ExceptionRequest,
    ExceptionRow,
    ExceptionsOverview,
    HistoryEntry,
    ManualEvidenceRow,
    RulingBrief,
    RulingRequest,
    RulingRow,
    StatusInfo,
    TimelineChange,
    TimelineCoverage,
    TimelineDay,
    WitnessCheck,
    WitnessSource,
)
from adjudicator.security import CLIENT_HEADER, actor_for
from adjudicator.status import STATUS_ORDER, TOOL_NAMES, CheckEvidence, check_tool

router = APIRouter(prefix="/api", tags=["Dockets"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]
AtQuery = Annotated[
    datetime | None,
    Query(description="Point in time (UTC). Defaults to now."),
]
TenantQuery = Annotated[uuid.UUID | None, Query(alias="tenantId")]


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return utcnow()
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _problem(error: DocketProblem) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if isinstance(error, NotFound)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(code, str(error))


def _status_info(docket: ControlDocket) -> StatusInfo:
    s = docket.status
    return StatusInfo(
        status=s.status,
        label=s.label,
        stale=s.stale,
        reasons=list(s.reasons),
        stale_reasons=list(s.stale_reasons),
    )


def _ruling_row(ruling: Ruling, view: RulingView | None = None) -> RulingRow:
    return RulingRow(
        id=ruling.id,
        decision=ruling.decision,
        note=ruling.note,
        author=ruling.author,
        created_at=ruling.created_at,
        freshness_days=ruling.freshness_days,
        review_status=view.state.status if view else None,
        review_reasons=[r.message for r in view.state.reasons] if view else [],
    )


def exception_row(
    exc: ControlException, control: Control, framework: Framework, state: str
) -> ExceptionRow:
    return ExceptionRow.model_validate(
        {
            "id": exc.id,
            "framework": framework.key,
            "framework_name": framework.name,
            "control_ref": control.ref,
            "control_title": control.title,
            "justification": exc.justification,
            "owner_name": exc.owner_name,
            "starts_at": exc.starts_at,
            "expires_at": exc.expires_at,
            "created_at": exc.created_at,
            "state": state,
        }
    )


def _detail(
    session: Session, tenant: Tenant, framework: Framework, docket: ControlDocket, at: datetime
) -> ControlDocketDetail:
    control = docket.control
    titles = check_titles(session, docket.checks)
    history = check_history(session, tenant.id, docket.checks, at)
    checks: list[DocketCheck] = []
    for ref in docket.checks:
        latest = docket.latest.get(ref)
        check = titles.get(ref)
        result = latest.result if latest else None
        checks.append(
            DocketCheck.model_validate(
                {
                    "check_ref": ref,
                    "title": check.title if check else ref,
                    "tool": check.tool if check else ref.split(":", 1)[0],
                    "outcome": result.outcome if result else None,
                    "executed_at": latest.run.executed_at if latest else None,
                    "run_id": latest.run.id if latest else None,
                    "severity": result.severity if result else None,
                    "details_redacted": result.details_redacted if result else None,
                    "original_outcome": result.original_outcome if result else None,
                    "override": result.override if result else None,
                    "history": [
                        HistoryEntry.model_validate(
                            {"outcome": h.outcome, "executed_at": h.executed_at, "run_id": h.run_id}
                        )
                        for h in history.get(ref, [])
                    ],
                }
            )
        )
    manual: list[ManualEvidenceRow] = []
    for item in docket.manual:
        artifact = session.get(Artifact, item.artifact_sha256) if item.artifact_sha256 else None
        if artifact is None:
            continue
        manual.append(
            ManualEvidenceRow.model_validate(
                {
                    "id": item.id,
                    "title": item.title,
                    "kind": item.kind,
                    "media_type": artifact.media_type,
                    "size": artifact.size,
                    "sha256": artifact.sha256,
                    "collected_at": item.collected_at,
                }
            )
        )
    witness_catalog = witnesses.load(get_settings().catalog_dir)
    groups_by_check = witness_catalog.by_check()
    all_titles = check_titles(session, [*docket.checks, *docket.witness_latest])

    def witness_check(view: witnesses.WitnessCheckView) -> WitnessCheck:
        found = all_titles.get(view.check_ref)
        return WitnessCheck(
            check_ref=view.check_ref,
            title=found.title if found else view.check_ref,
            outcome=view.outcome,
            executed_at=view.executed_at,
            run_id=view.run_id,
            fresh=view.fresh,
            mapped=view.mapped,
            group=view.group,
        )

    sources = witnesses.source_views(
        docket.checks,
        docket.latest,
        docket.witness_latest,
        groups_by_check,
        at=at,
        freshness_days=control.freshness_days,
    )
    views_by_ref = {c.check_ref: c for s in sources for c in s.checks}

    def side(items: tuple[CheckEvidence, ...]) -> list[WitnessCheck]:
        return [
            witness_check(views_by_ref[e.check_ref]) for e in items if e.check_ref in views_by_ref
        ]

    if framework.text_included:
        text, source = control.text, "catalog" if control.text else None
    else:
        text, source = control.owner_text, "owner" if control.owner_text else None
    return ControlDocketDetail.model_validate(
        {
            "tenant_id": tenant.id,
            "tenant_name": tenant.display_name,
            "framework": framework.key,
            "framework_name": framework.name,
            "text_included": framework.text_included,
            "at": at,
            "ref": control.ref,
            "title": control.title,
            "family": control.family,
            "text": text,
            "text_source": source,
            "freshness_days": control.freshness_days,
            "status": _status_info(docket),
            "checks": checks,
            "manual_evidence": manual,
            "ruling": _ruling_row(docket.ruling.ruling, docket.ruling) if docket.ruling else None,
            "earlier_rulings": [_ruling_row(r) for r in docket.rulings[1:]],
            "exceptions": [
                exception_row(e, control, framework, exception_state(e, at))
                for e in docket.exceptions
            ],
            "witnesses": [
                WitnessSource(
                    tool=s.tool,
                    label=TOOL_NAMES.get(s.tool, s.tool),
                    latest_at=s.latest_at,
                    fresh=s.fresh,
                    checks=[witness_check(c) for c in s.checks],
                )
                for s in sources
            ],
            "disagreements": [
                DisagreementRow(
                    group=d.group.key,
                    title=d.group.title,
                    note=d.group.note,
                    failing=side(d.failing),
                    passing=side(d.passing),
                )
                for d in docket.disagreements
            ],
        }
    )


def _load(
    session: Session, framework_key: str, ref: str, tenant_id: uuid.UUID | None
) -> tuple[Tenant, Framework, Control]:
    try:
        tenant = resolve_tenant(session, tenant_id)
        framework = get_framework(session, framework_key)
        control = get_control(session, framework, ref)
    except DocketProblem as error:
        raise _problem(error) from None
    return tenant, framework, control


def _fresh_detail(
    session: Session, tenant: Tenant, framework: Framework, control: Control
) -> ControlDocketDetail:
    at = utcnow()
    (docket,) = build_dockets(session, tenant, [control], at)
    return _detail(session, tenant, framework, docket, at)


@router.get("/dockets/{framework_key}", response_model=DocketSummary)
def docket_summary(
    framework_key: str, session: SessionDep, tenant_id: TenantQuery = None, at: AtQuery = None
) -> DocketSummary:
    when = _utc(at)
    try:
        tenant = resolve_tenant(session, tenant_id)
        framework = get_framework(session, framework_key)
    except DocketProblem as error:
        raise _problem(error) from None
    dockets = framework_dockets(session, tenant, framework, when)
    counts: Counter[str] = Counter(dict.fromkeys(STATUS_ORDER, 0))
    counts.update(d.status.status for d in dockets)
    counts["stale"] = sum(1 for d in dockets if d.status.stale)
    rows = [
        DocketControlRow(
            ref=d.control.ref,
            title=d.control.title,
            family=d.control.family,
            status=_status_info(d),
            mapped_checks=len(d.checks),
            checks_with_results=sum(1 for c in d.checks if c in d.latest),
            manual_evidence=len(d.manual),
            ruling=RulingBrief(
                decision=d.ruling.ruling.decision,
                review_status=d.ruling.state.status,
            )
            if d.ruling
            else None,
            exception_expires_at=d.active_exception.expires_at if d.active_exception else None,
        )
        for d in dockets
    ]
    return DocketSummary(
        tenant_id=tenant.id,
        tenant_name=tenant.display_name,
        framework=framework.key,
        framework_name=framework.name,
        at=when,
        counts=dict(counts),
        controls=rows,
    )


@router.get("/dockets/{framework_key}/controls/{ref}", response_model=ControlDocketDetail)
def docket_detail(
    framework_key: str,
    ref: str,
    session: SessionDep,
    tenant_id: TenantQuery = None,
    at: AtQuery = None,
) -> ControlDocketDetail:
    when = _utc(at)
    tenant, framework, control = _load(session, framework_key, ref, tenant_id)
    (docket,) = build_dockets(session, tenant, [control], when)
    return _detail(session, tenant, framework, docket, when)


DEFAULT_TIMELINE_DAYS = 90


@router.get(
    "/dockets/{framework_key}/controls/{ref}/timeline", response_model=ControlTimelineResponse
)
def docket_timeline(
    framework_key: str,
    ref: str,
    session: SessionDep,
    tenant_id: TenantQuery = None,
    period_from: Annotated[str | None, Query(alias="from")] = None,
    period_to: Annotated[str | None, Query(alias="to")] = None,
) -> ControlTimelineResponse:
    """Daily status, measured coverage and check changes over a period (default: 90 days)."""
    now = utcnow()
    tenant, framework, control = _load(session, framework_key, ref, tenant_id)
    try:
        end = date.fromisoformat(period_to) if period_to else now.date()
    except ValueError:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The end date must look like 2026-09-01, not {period_to!r}.",
        ) from None
    start = period_from or (end - timedelta(days=DEFAULT_TIMELINE_DAYS - 1)).isoformat()
    try:
        period = parse_period(start, end, today=now.date())
    except PeriodProblem as problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(problem)) from None
    timeline = control_timelines(session, tenant, [control], period, now=now)[control.id]
    titles = check_titles(session, timeline.check_refs)
    return ControlTimelineResponse(
        tenant_id=tenant.id,
        framework=framework.key,
        ref=control.ref,
        period_from=period.start,
        period_to=period.end,
        mapped_checks=len(timeline.check_refs),
        days=[
            TimelineDay(day=d.day, status=d.status, reasons=list(d.reasons)) for d in timeline.days
        ],
        coverage=TimelineCoverage(
            days=timeline.coverage.days,
            counts=dict(timeline.coverage.counts),
            line=timeline.coverage.line,
        ),
        changes=[
            TimelineChange(
                check_ref=e.check_ref,
                title=titles[e.check_ref].title if e.check_ref in titles else None,
                tool=check_tool(e.check_ref),
                before=e.before,
                after=e.after,
                at=e.executed_at,
                run_id=uuid.UUID(e.run_id),
                previous_at=e.previous_executed_at,
                previous_run_id=uuid.UUID(e.previous_run_id),
            )
            for e in timeline.events
        ],
    )


@router.post(
    "/dockets/{framework_key}/controls/{ref}/rulings",
    response_model=DocketWriteResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_ruling(
    framework_key: str, ref: str, body: RulingRequest, session: SessionDep, client: ClientDep
) -> DocketWriteResponse:
    tenant, framework, control = _load(session, framework_key, ref, body.tenant_id)
    try:
        record_ruling(
            session,
            tenant=tenant,
            framework=framework,
            control=control,
            decision=body.decision,
            note=body.note,
            freshness_days=body.freshness_days,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except DocketProblem as error:
        raise _problem(error) from None
    return DocketWriteResponse(
        message=f"Ruling recorded for {control.ref} and added to the ledger.",
        docket=_fresh_detail(session, tenant, framework, control),
    )


@router.post(
    "/dockets/{framework_key}/controls/{ref}/exceptions",
    response_model=DocketWriteResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_exception(
    framework_key: str, ref: str, body: ExceptionRequest, session: SessionDep, client: ClientDep
) -> DocketWriteResponse:
    tenant, framework, control = _load(session, framework_key, ref, body.tenant_id)
    try:
        exc = create_exception(
            session,
            tenant=tenant,
            framework=framework,
            control=control,
            justification=body.justification,
            owner_name=body.owner_name,
            expires_at=_utc(body.expires_at),
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except DocketProblem as error:
        raise _problem(error) from None
    return DocketWriteResponse(
        message=(
            f"Exception for {control.ref} recorded until "
            f"{exc.expires_at.date().isoformat()} and added to the ledger."
        ),
        docket=_fresh_detail(session, tenant, framework, control),
    )


@router.post(
    "/dockets/{framework_key}/controls/{ref}/evidence",
    response_model=DocketWriteResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_evidence(
    framework_key: str,
    ref: str,
    session: SessionDep,
    client: ClientDep,
    title: Annotated[str, Form(max_length=200)],
    file: Annotated[UploadFile, File()],
    tenant_id: Annotated[uuid.UUID | None, Form(alias="tenantId")] = None,
) -> DocketWriteResponse:
    tenant, framework, control = _load(session, framework_key, ref, tenant_id)
    data = await file.read(MAX_EVIDENCE_BYTES + 1)
    if len(data) > MAX_EVIDENCE_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The file is larger than {MAX_EVIDENCE_BYTES // (1024 * 1024)} MB.",
        )
    try:
        item, _ = add_manual_evidence(
            session,
            tenant=tenant,
            framework=framework,
            control=control,
            title=title,
            data=data,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except DocketProblem as error:
        raise _problem(error) from None
    return DocketWriteResponse(
        message=f"“{item.title}” attached to {control.ref} and added to the ledger.",
        docket=_fresh_detail(session, tenant, framework, control),
    )


@router.get("/exceptions", response_model=ExceptionsOverview)
def list_exceptions(
    session: SessionDep, tenant_id: TenantQuery = None, at: AtQuery = None
) -> ExceptionsOverview:
    when = _utc(at)
    try:
        tenant = resolve_tenant(session, tenant_id)
    except DocketProblem as error:
        raise _problem(error) from None
    grouped: dict[str, list[ExceptionRow]] = {"active": [], "expired": [], "scheduled": []}
    for exc, control, framework, state in exceptions_overview(session, tenant, when):
        grouped[state].append(exception_row(exc, control, framework, state))
    return ExceptionsOverview(tenant_id=tenant.id, at=when, **grouped)
