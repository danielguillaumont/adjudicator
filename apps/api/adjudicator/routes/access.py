"""Access reviews (Excommunicado): settings, campaigns, decisions, sheets, coverage.

Writes need the client header (like every write) and each one is ledgered.
Nothing here writes to Microsoft 365. Revocations are carried out by the owner
with a generated script, or by the CLI behind ADJ_ENABLE_REMEDIATION (never over
HTTP). Responses carry tokens, never raw identities; the one exception is the
remediation script, which needs real IDs to run and is an explicit opt-in.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from adjudicator.campaigns import (
    CampaignProblem,
    campaign_detail,
    campaign_summary,
    complete,
    coverage,
    create_campaign,
    decide,
    delegate,
    export_sheet,
    get_campaign,
    group_choices,
    import_sheet,
    list_campaigns,
    parse_scope,
    preview,
    remind,
    settings_view,
    update_settings,
)
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.models import ReviewCampaign, Tenant
from adjudicator.remediation_store import (
    RemediationProblem,
    generate_script,
    remediation_view,
)
from adjudicator.review_sheets import MAX_SHEET_BYTES, SheetRefused
from adjudicator.schemas import (
    AccessCoverage,
    AccessSettingsRead,
    AccessSettingsUpdate,
    CampaignCreate,
    CampaignDetail,
    CampaignList,
    CampaignPreview,
    CampaignPreviewRequest,
    CampaignQualityRead,
    CampaignSummary,
    CampaignWriteResponse,
    DecisionRequest,
    DelegateRequest,
    GroupChoices,
    RemediationView,
    ReminderResponse,
    ScriptRequest,
    SheetRequest,
    TenantRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api/access", tags=["Access reviews"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]
TenantQuery = Annotated[uuid.UUID | None, Query(alias="tenantId")]
DECISION_WORDS = {"keep": "Keep", "revoke": "Revoke", "needs_info": "Needs info"}


def _tenant(session: Session, tenant_id: uuid.UUID | None) -> Tenant:
    try:
        return resolve_tenant(session, tenant_id)
    except NotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


def _campaign(session: Session, campaign_id: uuid.UUID) -> tuple[ReviewCampaign, Tenant]:
    found = session.get(ReviewCampaign, campaign_id)
    tenant = session.get(Tenant, found.tenant_id) if found else None
    if found is None or tenant is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That access review doesn't exist. Pick one from the list."
        )
    return get_campaign(session, tenant, campaign_id), tenant


def _problem(error: CampaignProblem | SheetRefused) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


def _detail(session: Session, tenant: Tenant, found: ReviewCampaign) -> CampaignDetail:
    session.expire_all()
    fresh = session.get(ReviewCampaign, found.id)
    if fresh is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That access review doesn't exist.")
    return CampaignDetail.model_validate(campaign_detail(session, tenant, fresh))


# ---------------------------------------------------------------- settings


@router.get("/settings", response_model=AccessSettingsRead)
def read_settings(session: SessionDep, tenant_id: TenantQuery = None) -> AccessSettingsRead:
    tenant = _tenant(session, tenant_id)
    return AccessSettingsRead.model_validate(settings_view(session, tenant))


@router.put("/settings", response_model=AccessSettingsRead)
def write_settings(
    body: AccessSettingsUpdate, session: SessionDep, client: ClientDep
) -> AccessSettingsRead:
    """Partner domains, break-glass accounts and the Global Administrator limit."""
    tenant = _tenant(session, body.tenant_id)
    try:
        update_settings(
            session,
            tenant=tenant,
            partner_domains=body.partner_domains,
            break_glass_keys=body.break_glass,
            global_admin_limit=body.global_admin_limit,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    return AccessSettingsRead.model_validate(settings_view(session, tenant))


@router.get("/groups", response_model=GroupChoices)
def groups(session: SessionDep, tenant_id: TenantQuery = None) -> GroupChoices:
    """Groups in the latest snapshot, for choosing what a campaign reviews."""
    tenant = _tenant(session, tenant_id)
    return GroupChoices.model_validate({"groups": group_choices(session, tenant)})


@router.get("/coverage", response_model=AccessCoverage)
def access_coverage(session: SessionDep, tenant_id: TenantQuery = None) -> AccessCoverage:
    """Unreviewed and stale grants in the latest snapshot, against completed reviews."""
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return AccessCoverage(
            snapshot=None,
            last_review=None,
            counts=None,
            open_campaigns=0,
            overdue_campaigns=0,
            summary="No tenant yet.",
            grants=[],
        )
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return AccessCoverage.model_validate(coverage(session, tenant))


# --------------------------------------------------------------- campaigns


@router.get("/campaigns", response_model=CampaignList)
def campaigns(session: SessionDep, tenant_id: TenantQuery = None) -> CampaignList:
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return CampaignList(tenant=None, campaigns=[])
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return CampaignList(
        tenant=TenantRead.model_validate(tenant),
        campaigns=[
            CampaignSummary.model_validate(campaign_summary(c, tenant.redaction_salt))
            for c in list_campaigns(session, tenant)
        ],
    )


@router.post("/campaigns/preview", response_model=CampaignPreview)
def campaign_preview(body: CampaignPreviewRequest, session: SessionDep) -> CampaignPreview:
    """How many items a campaign with this scope would have. Writes nothing."""
    tenant = _tenant(session, body.tenant_id)
    try:
        scope = parse_scope(body.scope.groups, body.scope.group_keys)
        return CampaignPreview.model_validate(preview(session, tenant, scope))
    except CampaignProblem as error:
        raise _problem(error) from None


@router.post(
    "/campaigns", response_model=CampaignWriteResponse, status_code=status.HTTP_201_CREATED
)
def new_campaign(
    body: CampaignCreate, session: SessionDep, client: ClientDep
) -> CampaignWriteResponse:
    tenant = _tenant(session, body.tenant_id)
    try:
        created = create_campaign(
            session,
            tenant=tenant,
            name=body.name,
            scope=parse_scope(body.scope.groups, body.scope.group_keys),
            reviewers={str(k): v for k, v in body.reviewers.items()},
            due_at=body.due_at,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    detail = _detail(session, tenant, created)
    return CampaignWriteResponse(
        message=f"Access review started with {detail.items} items and added to the ledger.",
        campaign=detail,
    )


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetail)
def campaign(campaign_id: uuid.UUID, session: SessionDep) -> CampaignDetail:
    found, tenant = _campaign(session, campaign_id)
    return CampaignDetail.model_validate(campaign_detail(session, tenant, found))


@router.post("/campaigns/{campaign_id}/decisions", response_model=CampaignWriteResponse)
def decisions(
    campaign_id: uuid.UUID, body: DecisionRequest, session: SessionDep, client: ClientDep
) -> CampaignWriteResponse:
    found, tenant = _campaign(session, campaign_id)
    try:
        items = decide(
            session,
            tenant=tenant,
            campaign=found,
            item_ids=body.item_ids,
            decision=body.decision,
            justification=body.justification,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    count = len(items)
    noun = "item" if count == 1 else "items"
    each = "added to the ledger" if count == 1 else "each added to the ledger"
    return CampaignWriteResponse(
        message=f"{DECISION_WORDS[body.decision]} recorded for {count} {noun}, {each}.",
        campaign=_detail(session, tenant, found),
    )


@router.get("/campaigns/{campaign_id}/quality", response_model=CampaignQualityRead)
def campaign_quality_view(campaign_id: uuid.UUID, session: SessionDep) -> CampaignQualityRead:
    """How decisions were made so far: pace, bulk use, flags and keep streaks (evidence only)."""
    from adjudicator.review_quality_store import campaign_quality

    found, _tenant = _campaign(session, campaign_id)
    return CampaignQualityRead.model_validate(campaign_quality(session, found).to_json())


@router.post("/campaigns/{campaign_id}/delegate", response_model=CampaignWriteResponse)
def delegate_items(
    campaign_id: uuid.UUID, body: DelegateRequest, session: SessionDep, client: ClientDep
) -> CampaignWriteResponse:
    found, tenant = _campaign(session, campaign_id)
    try:
        moved = delegate(
            session,
            tenant=tenant,
            campaign=found,
            item_ids=body.item_ids,
            to_reviewer=body.to_reviewer,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    noun = "item" if len(moved) == 1 else "items"
    return CampaignWriteResponse(
        message=f"{len(moved)} {noun} delegated to {body.to_reviewer.strip()}, ledgered.",
        campaign=_detail(session, tenant, found),
    )


@router.post("/campaigns/{campaign_id}/reminders", response_model=ReminderResponse)
def remind_reviewers(
    campaign_id: uuid.UUID, session: SessionDep, client: ClientDep
) -> ReminderResponse:
    found, tenant = _campaign(session, campaign_id)
    try:
        waiting = remind(
            session,
            tenant=tenant,
            campaign=found,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    people = len(waiting)
    return ReminderResponse(
        message=(
            f"Reminder recorded for {people} reviewer{'s' if people != 1 else ''}. "
            "Pass it on: Adjudicator doesn't send it."
        ),
        reviewers=waiting,
    )


@router.post("/campaigns/{campaign_id}/complete", response_model=CampaignWriteResponse)
def complete_campaign(
    campaign_id: uuid.UUID, session: SessionDep, client: ClientDep
) -> CampaignWriteResponse:
    found, tenant = _campaign(session, campaign_id)
    try:
        complete(
            session,
            tenant=tenant,
            campaign=found,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    detail = _detail(session, tenant, found)
    controls = ", ".join(e.control_ref for e in detail.evidence) or "no mapped controls"
    return CampaignWriteResponse(
        message=f"Access review completed. Its report is now evidence for {controls}.",
        campaign=detail,
    )


@router.post("/campaigns/{campaign_id}/sheets")
def sheet(
    campaign_id: uuid.UUID, body: SheetRequest, session: SessionDep, client: ClientDep
) -> Response:
    """A reviewer's items as XLSX or CSV, for someone who won't use the app."""
    found, tenant = _campaign(session, campaign_id)
    try:
        data, filename, media = export_sheet(
            session,
            tenant=tenant,
            campaign=found,
            reviewer=body.reviewer,
            fmt=body.format,
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except CampaignProblem as error:
        raise _problem(error) from None
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/campaigns/{campaign_id}/sheets/import", response_model=CampaignWriteResponse)
async def import_reviewer_sheet(
    campaign_id: uuid.UUID,
    session: SessionDep,
    client: ClientDep,
    file: Annotated[UploadFile, File()],
) -> CampaignWriteResponse:
    """Apply a filled-in reviewer sheet. All or nothing."""
    found, tenant = _campaign(session, campaign_id)
    data = await file.read(MAX_SHEET_BYTES + 1)
    if len(data) > MAX_SHEET_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"The file is larger than {MAX_SHEET_BYTES // (1024 * 1024)} MB.",
        )
    try:
        result = import_sheet(
            session,
            tenant=tenant,
            campaign=found,
            data=data,
            filename=file.filename or "",
            actor=actor_for(client),
            data_dir=get_settings().data_dir,
        )
    except (CampaignProblem, SheetRefused) as error:
        session.rollback()
        raise _problem(error) from None
    unchanged = f", {result.unchanged} unchanged" if result.unchanged else ""
    return CampaignWriteResponse(
        message=(
            f"Imported {result.rows} rows: {result.decided} decisions recorded{unchanged}. "
            "Each is in the ledger."
        ),
        campaign=_detail(session, tenant, found),
    )


# ------------------------------------------------------------ excommunication


@router.get("/campaigns/{campaign_id}/remediation", response_model=RemediationView)
def remediation(campaign_id: uuid.UUID, session: SessionDep) -> RemediationView:
    """What became of each revoke decision: planned, verified, not observed, blocked."""
    found, tenant = _campaign(session, campaign_id)
    view = remediation_view(
        session, tenant, found, direct_enabled=get_settings().enable_remediation
    )
    return RemediationView.model_validate(view)


@router.post("/campaigns/{campaign_id}/remediation/script")
def remediation_script(
    campaign_id: uuid.UUID, body: ScriptRequest, session: SessionDep, client: ClientDep
) -> Response:
    """The PowerShell script for the open revocations. It holds real IDs: opt-in, ledgered."""
    found, tenant = _campaign(session, campaign_id)
    if not body.include_raw_ids:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The script contains your tenant's real object IDs so it can run. "
            "Confirm you want them (includeRawIds: true) and keep the file private.",
        )
    try:
        text, filename = generate_script(
            session,
            tenant=tenant,
            campaign=found,
            data_dir=get_settings().data_dir,
            actor=actor_for(client),
        )
    except RemediationProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    # A BOM so Windows PowerShell 5.1 reads the file as UTF-8.
    return Response(
        content=("\ufeff" + text).encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
