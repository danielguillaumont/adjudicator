"""Alert channels: list, add, change, remove, send a test, and the dry-run preview."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from adjudicator.alerts import ALERT_KINDS, KIND_LABELS, AlertProblem
from adjudicator.alerts_store import (
    Delivery,
    add_channel,
    channel_view,
    channels,
    dispatch,
    get_channel,
    last_delivery,
    preview,
    remove_channel,
    send_test,
    update_channel,
)
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.models import AlertChannel, Tenant
from adjudicator.routes.access import TenantQuery, _tenant
from adjudicator.schemas import (
    AlertChannelCreate,
    AlertChannelRead,
    AlertChannelUpdate,
    AlertDeliveryResult,
    AlertKindOption,
    AlertRead,
    AlertsView,
    TenantRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api/alerts", tags=["Alerts"])
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]


def _channel(session: Session, tenant: Tenant, channel_id: uuid.UUID) -> AlertChannel:
    try:
        return get_channel(session, tenant, channel_id)
    except AlertProblem as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None


def _read(session: Session, channel: AlertChannel) -> AlertChannelRead:
    return AlertChannelRead.model_validate(channel_view(channel, last_delivery(session, channel)))


def _result(delivery: Delivery) -> AlertDeliveryResult:
    return AlertDeliveryResult(
        channel_id=delivery.channel_id,
        channel_name=delivery.channel_name,
        status=delivery.status,
        alert_count=delivery.alert_count,
        http_status=delivery.http_status,
        error=delivery.error,
    )


@router.get("", response_model=AlertsView)
def view(session: SessionDep, tenant_id: TenantQuery = None) -> AlertsView:
    """Channels, and every current alert with the channels it would go to (a dry run)."""
    tenant = _tenant(session, tenant_id)
    alerts, pending = preview(session, tenant)
    return AlertsView(
        tenant=TenantRead.model_validate(tenant),
        kinds=[AlertKindOption(kind=k, label=KIND_LABELS[k]) for k in ALERT_KINDS],
        channels=[_read(session, c) for c in channels(session, tenant)],
        alerts=[
            AlertRead.model_validate(
                {
                    "key": a.key,
                    "kind": a.kind,
                    "kind_label": KIND_LABELS.get(a.kind, a.kind),
                    "title": a.title,
                    "detail": a.detail,
                    "link": a.link,
                    "occurred_at": a.occurred_at,
                    "pending_for": [cid for cid, keys in pending.items() if a.key in keys],
                }
            )
            for a in alerts
        ],
    )


@router.post("/channels", response_model=AlertChannelRead, status_code=status.HTTP_201_CREATED)
def create(
    body: AlertChannelCreate, session: SessionDep, client: ClientDep, tenant_id: TenantQuery = None
) -> AlertChannelRead:
    tenant = _tenant(session, tenant_id)
    try:
        channel = add_channel(
            session,
            tenant,
            name=body.name,
            kind=body.kind,
            url=body.url,
            kinds=list(body.kinds),
            data_dir=get_settings().data_dir,
            actor=actor_for(client),
        )
    except AlertProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return _read(session, channel)


@router.put("/channels/{channel_id}", response_model=AlertChannelRead)
def change(
    channel_id: uuid.UUID,
    body: AlertChannelUpdate,
    session: SessionDep,
    _client: ClientDep,
    tenant_id: TenantQuery = None,
) -> AlertChannelRead:
    tenant = _tenant(session, tenant_id)
    channel = _channel(session, tenant, channel_id)
    try:
        update_channel(
            session,
            channel,
            kinds=list(body.kinds) if body.kinds is not None else None,
            enabled=body.enabled,
        )
    except AlertProblem as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return _read(session, channel)


@router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(
    channel_id: uuid.UUID, session: SessionDep, client: ClientDep, tenant_id: TenantQuery = None
) -> None:
    tenant = _tenant(session, tenant_id)
    channel = _channel(session, tenant, channel_id)
    remove_channel(
        session, tenant, channel, data_dir=get_settings().data_dir, actor=actor_for(client)
    )


@router.post("/channels/{channel_id}/test", response_model=AlertDeliveryResult)
def test(
    channel_id: uuid.UUID, session: SessionDep, _client: ClientDep, tenant_id: TenantQuery = None
) -> AlertDeliveryResult:
    """Send a clearly marked test message to one channel."""
    tenant = _tenant(session, tenant_id)
    channel = _channel(session, tenant, channel_id)
    return _result(send_test(session, tenant, channel, public_url=get_settings().public_url))


@router.post("/dispatch", response_model=list[AlertDeliveryResult])
def send_now(
    session: SessionDep, _client: ClientDep, tenant_id: TenantQuery = None
) -> list[AlertDeliveryResult]:
    """Send each channel what it hasn't had yet (the same as `adj alerts run`)."""
    tenant = _tenant(session, tenant_id)
    return [_result(d) for d in dispatch(session, tenant, public_url=get_settings().public_url)]
