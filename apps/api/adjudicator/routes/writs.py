"""Writs (evidence packs): export, preview the summary, and list past exports."""

from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import oscal_export
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, get_framework, resolve_tenant
from adjudicator.keys import public_key_id
from adjudicator.ledger import stored_public_key
from adjudicator.models import Framework, LedgerEntry, Tenant, utcnow
from adjudicator.schemas import TenantRead, WritExportRequest, WritList, WritRow
from adjudicator.security import CLIENT_HEADER, actor_for
from adjudicator.writ import WritRefused, collect, export_writ, parse_period
from adjudicator.writ_summary import render_summary

router = APIRouter(prefix="/api/writs", tags=["Writs"])
SessionDep = Annotated[Session, Depends(get_session)]

# The summary is self-contained: no scripts, no external anything.
SUMMARY_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
)


def _resolve(
    session: Session, tenant_id: uuid.UUID | None, framework_key: str
) -> tuple[Tenant, Framework]:
    try:
        return resolve_tenant(session, tenant_id), get_framework(session, framework_key)
    except DocketProblem as error:
        code = (
            status.HTTP_404_NOT_FOUND
            if isinstance(error, NotFound)
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, str(error)) from None


def _refused(error: WritRefused) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


@router.get("", response_model=WritList)
def list_writs(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> WritList:
    """Writs exported for the tenant, newest first, from the ledger."""
    key = stored_public_key(get_settings().data_dir)
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return WritList(tenant=None, key_id=public_key_id(key) if key else None, writs=[])
    except DocketProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    names = dict(session.execute(select(Framework.key, Framework.name)).all())
    entries = session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.tenant_id == tenant.id, LedgerEntry.entry_type == "writ.exported")
        .order_by(LedgerEntry.seq.desc())
        .limit(100)
    )
    writs = [
        WritRow(
            ledger_seq=e.seq,
            created_at=e.created_at,
            actor=e.actor,
            framework=e.payload["framework"],
            framework_name=names.get(e.payload["framework"], e.payload["framework"]),
            period_from=date.fromisoformat(e.payload["periodFrom"]),
            period_to=date.fromisoformat(e.payload["periodTo"]),
            head_seq=e.payload["headSeq"],
            manifest_sha256=e.payload["manifestSha256"],
            zip_sha256=e.payload["zipSha256"],
            file_count=e.payload["fileCount"],
            includes_raw=e.payload["includesRaw"],
        )
        for e in entries
    ]
    return WritList(
        tenant=TenantRead.model_validate(tenant),
        key_id=public_key_id(key) if key else None,
        writs=writs,
    )


@router.get("/summary", response_class=HTMLResponse)
def preview_summary(
    session: SessionDep,
    framework: Annotated[str, Query(min_length=1, max_length=60)],
    period_from: Annotated[str, Query(alias="from")],
    period_to: Annotated[str, Query(alias="to")],
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> HTMLResponse:
    """The writ's summary.html for these settings, unsigned. Records nothing."""
    tenant, fw = _resolve(session, tenant_id, framework)
    now = utcnow()
    try:
        period = parse_period(period_from, period_to, today=now.date())
        content = collect(
            session,
            data_dir=get_settings().data_dir,
            tenant=tenant,
            framework=fw,
            period=period,
            actor="preview",
            now=now,
        )
    except WritRefused as error:
        raise _refused(error) from None
    return HTMLResponse(
        render_summary(content, preview=True),
        headers={
            "Content-Security-Policy": SUMMARY_CSP,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/oscal",
    responses={200: {"content": {"application/json": {}}, "description": "An OSCAL document."}},
)
def export_oscal(
    session: SessionDep,
    framework: Annotated[str, Query(min_length=1, max_length=60)],
    period_from: Annotated[str, Query(alias="from")],
    period_to: Annotated[str, Query(alias="to")],
    kind: Annotated[str, Query(pattern="^(assessment-results|poam)$")] = "assessment-results",
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> Response:
    """OSCAL 1.2.3 Assessment Results or POA&M for these settings. Unsigned and records
    nothing; the signed copies are inside an exported writ (oscal/)."""
    tenant, fw = _resolve(session, tenant_id, framework)
    now = utcnow()
    try:
        period = parse_period(period_from, period_to, today=now.date())
        content = collect(
            session,
            data_dir=get_settings().data_dir,
            tenant=tenant,
            framework=fw,
            period=period,
            actor="OSCAL export",
            now=now,
        )
    except WritRefused as error:
        raise _refused(error) from None
    document = (
        oscal_export.assessment_results(content)
        if kind == "assessment-results"
        else oscal_export.poam(content)
    )
    if document is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Nothing is open for this period (no Failing, Partial or Conflicting control and no "
            "active exception), so there is no POA&M to export.",
        )
    name = f"oscal-{kind}-{tenant.primary_domain}-{fw.key}-{period.start}-to-{period.end}.json"
    return Response(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}, "description": "The signed writ."}},
)
def export(
    body: WritExportRequest,
    session: SessionDep,
    client: Annotated[str, Header(alias=CLIENT_HEADER)] = "unknown",
) -> Response:
    """Build, sign and download a writ, and record it in the ledger."""
    tenant, fw = _resolve(session, body.tenant_id, body.framework)
    now = utcnow()
    try:
        period = parse_period(body.period_from, body.period_to, today=now.date())
        writ = export_writ(
            session,
            data_dir=get_settings().data_dir,
            tenant=tenant,
            framework=fw,
            period=period,
            include_raw=body.include_raw,
            actor=actor_for(client),
            now=now,
        )
    except WritRefused as error:
        session.rollback()
        raise _refused(error) from None
    return Response(
        writ.data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{writ.file_name}"',
            "Cache-Control": "no-store",
            "X-Adjudicator-Ledger-Seq": str(writ.ledger_seq),
        },
    )
