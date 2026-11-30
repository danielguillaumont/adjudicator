"""Frameworks, controls, checks and mappings (curated, AI-suggested and owner-made)."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from adjudicator.ai_providers import describe, provider_from_settings
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.frameworks import (
    MappingProblem,
    add_owner_mapping,
    decide_mapping,
    store_suggestions,
)
from adjudicator.grounded_extraction import (
    GroundingError,
    Provider,
    ProviderFailure,
)
from adjudicator.mapping_suggestions import CheckSource, ConsentRequired, ControlSource, suggest
from adjudicator.models import Check, Control, Framework, Mapping
from adjudicator.schemas import (
    AiStatus,
    CheckRow,
    ControlMappingRow,
    ControlRow,
    FrameworkDetail,
    FrameworkSummary,
    MappingCounts,
    MappingDecisionRequest,
    MappingRow,
    OwnerMappingRequest,
    SuggestionRequest,
    SuggestionResponse,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api", tags=["Frameworks"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]

SENDS = (
    "The check's reference and title, and the published text of every control in the "
    "chosen framework. No tenant data, results or licensed text."
)


ProviderFactory = Callable[[], Provider]


def _configured_provider() -> Provider:
    return provider_from_settings(get_settings())


def get_ai_provider() -> ProviderFactory:
    """A factory, so consent and input are checked before the provider is built.

    Tests override this with the deterministic fake provider.
    """
    return _configured_provider


def _framework(session: Session, key: str) -> Framework:
    framework = session.scalar(select(Framework).where(Framework.key == key))
    if framework is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No framework {key!r}. Run `adj catalog sync` if the list is empty.",
        )
    return framework


def _summaries(session: Session, frameworks: list[Framework]) -> list[FrameworkSummary]:
    ids = [f.id for f in frameworks]
    control_counts = dict(
        session.execute(
            select(Control.framework_id, func.count())
            .where(Control.framework_id.in_(ids))
            .group_by(Control.framework_id)
        ).all()
    )
    owner_counts = dict(
        session.execute(
            select(Control.framework_id, func.count())
            .where(Control.framework_id.in_(ids), Control.owner_text.is_not(None))
            .group_by(Control.framework_id)
        ).all()
    )
    status_counts: dict[uuid.UUID, Counter[str]] = defaultdict(Counter)
    mapped: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for framework_id, control_id, mapping_status in session.execute(
        select(Control.framework_id, Mapping.control_id, Mapping.status)
        .join(Control, Mapping.control_id == Control.id)
        .where(Control.framework_id.in_(ids))
    ).all():
        status_counts[framework_id][mapping_status] += 1
        if mapping_status == "approved":
            mapped[framework_id].add(control_id)
    return [
        FrameworkSummary(
            key=f.key,
            name=f.name,
            version=f.version,
            licence=f.licence,
            source=f.source,
            text_included=f.text_included,
            control_count=control_counts.get(f.id, 0),
            mapped_control_count=len(mapped[f.id]),
            owner_text_count=owner_counts.get(f.id, 0),
            mappings=MappingCounts(**status_counts[f.id]),
            ai_available=f.text_included,
        )
        for f in frameworks
    ]


@router.get("/frameworks", response_model=list[FrameworkSummary])
def list_frameworks(session: SessionDep) -> list[FrameworkSummary]:
    frameworks = list(session.scalars(select(Framework).order_by(Framework.name)))
    return _summaries(session, frameworks)


@router.get("/frameworks/{key}", response_model=FrameworkDetail)
def framework_detail(key: str, session: SessionDep) -> FrameworkDetail:
    framework = _framework(session, key)
    summary = _summaries(session, [framework])[0]
    controls = list(
        session.scalars(
            select(Control).where(Control.framework_id == framework.id).order_by(Control.position)
        )
    )
    rows: dict[uuid.UUID, list[ControlMappingRow]] = defaultdict(list)
    for mapping, title in session.execute(
        select(Mapping, Check.title)
        .join(Check, Mapping.check_ref == Check.check_ref)
        .join(Control, Mapping.control_id == Control.id)
        .where(Control.framework_id == framework.id)
        .order_by(Mapping.check_ref)
    ).all():
        rows[mapping.control_id].append(
            ControlMappingRow(
                id=mapping.id,
                check_ref=mapping.check_ref,
                check_title=title,
                origin=mapping.origin,
                status=mapping.status,
            )
        )
    control_rows = []
    for control in controls:
        text, source = control.text, "catalog" if control.text else None
        if text is None and control.owner_text:
            text, source = control.owner_text, "owner"
        control_rows.append(
            ControlRow(
                ref=control.ref,
                title=control.title,
                family=control.family,
                text=text,
                text_source=source,
                mappings=rows[control.id],
            )
        )
    return FrameworkDetail(**summary.model_dump(), controls=control_rows)


def _mapping_rows(session: Session, mappings: list[Mapping]) -> list[MappingRow]:
    if not mappings:
        return []
    checks = {
        c.check_ref: c
        for c in session.scalars(
            select(Check).where(Check.check_ref.in_({m.check_ref for m in mappings}))
        )
    }
    return [
        MappingRow(
            id=m.id,
            check_ref=m.check_ref,
            check_title=checks[m.check_ref].title,
            tool=checks[m.check_ref].tool,
            framework=m.control.framework.key,
            framework_name=m.control.framework.name,
            control_ref=m.control.ref,
            control_title=m.control.title,
            origin=m.origin,
            status=m.status,
            rationale=m.rationale,
            citation_excerpt=m.citation_excerpt,
            suggested_by=m.suggested_by,
            created_at=m.created_at,
            decided_at=m.decided_at,
            decided_by=m.decided_by,
            decision_note=m.decision_note,
        )
        for m in mappings
    ]


@router.get("/mappings", response_model=list[MappingRow])
def list_mappings(
    session: SessionDep,
    framework: str | None = None,
    mapping_status: Annotated[
        Literal["pending", "approved", "rejected"] | None, Query(alias="status")
    ] = None,
    origin: Literal["curated", "ai_suggested", "owner"] | None = None,
    check_ref: Annotated[str | None, Query(alias="checkRef")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[MappingRow]:
    query = (
        select(Mapping)
        .join(Control, Mapping.control_id == Control.id)
        .join(Framework, Control.framework_id == Framework.id)
        .options(joinedload(Mapping.control).joinedload(Control.framework))
        .order_by(Mapping.created_at.desc(), Mapping.check_ref)
        .limit(limit)
    )
    if framework:
        query = query.where(Framework.key == framework)
    if mapping_status:
        query = query.where(Mapping.status == mapping_status)
    if origin:
        query = query.where(Mapping.origin == origin)
    if check_ref:
        query = query.where(Mapping.check_ref == check_ref)
    return _mapping_rows(session, list(session.scalars(query).unique()))


@router.post("/mappings", response_model=MappingRow, status_code=status.HTTP_201_CREATED)
def create_mapping(body: OwnerMappingRequest, session: SessionDep, client: ClientDep) -> MappingRow:
    try:
        mapping = add_owner_mapping(
            session,
            check_ref=body.check_ref,
            framework_key=body.framework,
            control_ref=body.control_ref,
            rationale=body.rationale,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except MappingProblem as exc:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return _mapping_rows(session, [mapping])[0]


@router.post("/mappings/{mapping_id}/decision", response_model=MappingRow)
def decide(
    mapping_id: uuid.UUID, body: MappingDecisionRequest, session: SessionDep, client: ClientDep
) -> MappingRow:
    try:
        mapping = decide_mapping(
            session,
            mapping_id,
            decision=body.decision,
            note=body.note,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such mapping.") from None
    except MappingProblem as exc:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return _mapping_rows(session, [mapping])[0]


@router.get("/checks", response_model=list[CheckRow])
def list_checks(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[CheckRow]:
    approved = (
        select(Mapping.check_ref, func.count().label("n"))
        .where(Mapping.status == "approved")
        .group_by(Mapping.check_ref)
        .subquery()
    )
    query = (
        select(Check, func.coalesce(approved.c.n, 0))
        .outerjoin(approved, approved.c.check_ref == Check.check_ref)
        .order_by(Check.check_ref)
        .limit(limit)
    )
    if q:
        needle = f"%{q.lower()}%"
        query = query.where(
            func.lower(Check.check_ref).like(needle) | func.lower(Check.title).like(needle)
        )
    return [
        CheckRow(check_ref=c.check_ref, tool=c.tool, title=c.title, approved_mappings=n)
        for c, n in session.execute(query).all()
    ]


@router.get("/ai", response_model=AiStatus)
def ai_status() -> AiStatus:
    return AiStatus(**describe(get_settings()), sends=SENDS)


@router.post("/mappings/suggestions", response_model=SuggestionResponse)
def suggest_mappings(
    body: SuggestionRequest,
    session: SessionDep,
    provider_factory: Annotated[ProviderFactory, Depends(get_ai_provider)],
) -> SuggestionResponse:
    if not body.consent:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Tick the consent box first: nothing is sent to the AI provider without it.",
        )
    framework = _framework(session, body.framework)
    if not framework.text_included:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{framework.name} ships IDs only, so there's no control text to ground a "
            "suggestion. Map it yourself, or use NIST CSF 2.0 or CISA SCuBA.",
        )
    check = session.get(Check, body.check_ref)
    if check is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No check {body.check_ref!r}.")
    controls = [
        ControlSource(ref=c.ref, text=c.text)
        for c in session.scalars(
            select(Control).where(Control.framework_id == framework.id).order_by(Control.position)
        )
        if c.text
    ]
    try:
        provider = provider_factory()
    except ProviderFailure as exc:
        # Off (ProviderDisabled) or misconfigured: say which setting to change.
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    try:
        suggestions = suggest(
            provider,
            check=CheckSource(check_ref=check.check_ref, title=check.title),
            framework_name=framework.name,
            controls=controls,
            consent=body.consent,
        )
    except ConsentRequired as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except GroundingError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{exc} Nothing was saved."
        ) from None
    except ProviderFailure as exc:
        # Provider messages are written to be safe to show: no bodies, no keys.
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    stored = store_suggestions(
        session,
        check_ref=check.check_ref,
        framework_key=framework.key,
        suggestions=suggestions,
        suggested_by=f"{provider.name}:{provider.model}",
    )
    if stored.created:
        message = f"{len(stored.created)} suggestion(s) waiting for your review."
    elif stored.already_mapped:
        message = "The model suggested only controls this check is already mapped to."
    else:
        message = "The model found no control that this check is direct evidence for."
    return SuggestionResponse(
        created=_mapping_rows(session, list(stored.created)),
        already_mapped=list(stored.already_mapped),
        message=message,
    )
