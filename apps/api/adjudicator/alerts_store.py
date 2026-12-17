"""Alerts: gather them from the database, deliver them to channels, record it.

``dispatch`` runs after every import and identity snapshot, and from
``adj alerts run`` (schedule it daily for the time-based alerts). Delivery
never fails the import that triggered it.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.access_review import coverage_of, expiring_credential
from adjudicator.alerts import (
    ALERT_KINDS,
    TEST_ALERT,
    Alert,
    AlertProblem,
    check_url,
    new_alerts,
    payload_for,
    url_hint,
)
from adjudicator.campaigns import (
    completed_reviews,
    effective_status,
    latest_snapshot,
    list_campaigns,
    progress,
    snapshot_grant_facts,
)
from adjudicator.models import AlertChannel, AlertDelivery, AlertSent, Tenant
from adjudicator.overview import build_overview

log = logging.getLogger(__name__)

DRIFT_DAYS = 7
TIMEOUT_SECONDS = 10.0
NAME_MAX = 80
ASSIGNMENT_WORDS = {
    "active": "active role",
    "eligible": "eligible role",
    "member": "member",
    "owner": "owner",
    "app_permission": "app permission",
    "delegated_grant": "delegated permission",
}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _day(value: datetime) -> str:
    return _aware(value).strftime("%d %b %Y")


# ------------------------------------------------------------------ gathering


def current_alerts(session: Session, tenant: Tenant, now: datetime | None = None) -> list[Alert]:
    """Every alert that holds right now, most important kinds first."""
    now = _aware(now or datetime.now(UTC))
    alerts: list[Alert] = []
    alerts.extend(_privileged_grants(session, tenant))
    overview = build_overview(session, tenant, now)
    since = now - timedelta(days=DRIFT_DAYS)
    for event in overview.drift:
        if not event.is_regression or event.executed_at < since:
            continue
        title = overview.check_titles.get(event.check_ref, "")
        alerts.append(
            Alert(
                key=f"drift:{event.run_id}:{event.check_ref}",
                kind="drift",
                title=f"{event.check_ref}: {event.before} → {event.after}"
                + (f" ({title})" if title else ""),
                detail=f"{event.tool.capitalize()} run of {_day(event.executed_at)}, compared "
                f"with the run of {_day(event.previous_executed_at)}.",
                link=f"/runs?run={event.run_id}",
                occurred_at=event.executed_at,
            )
        )
    for stale in overview.stale_rulings:
        ruling = stale.docket.ruling
        if ruling is None:
            continue
        ref = stale.docket.control.ref
        alerts.append(
            Alert(
                key=f"stale-ruling:{ruling.ruling.id}",
                kind="stale_ruling",
                title=f"{stale.framework.name} {ref}: the ruling is stale",
                detail=" ".join(r.message for r in ruling.state.reasons)
                or "The ruling needs to be made again.",
                link=f"/dockets?framework={stale.framework.key}&control={ref}",
            )
        )
    for campaign in list_campaigns(session, tenant):
        if effective_status(campaign, now) != "overdue":
            continue
        counts = progress(campaign.items)
        total = sum(counts.values())
        decided = total - counts["undecided"]
        alerts.append(
            Alert(
                key=f"overdue-campaign:{campaign.id}",
                kind="overdue_campaign",
                title=f"{campaign.name} is overdue",
                detail=f"It was due on {_day(campaign.due_at)}. "
                f"{decided} of {total} items are decided.",
                link=f"/access/campaigns/review?campaign={campaign.id}",
                occurred_at=_aware(campaign.due_at),
            )
        )
    alerts.extend(_expiring_credentials(session, tenant))
    from adjudicator.documents_store import reminder_alerts

    alerts.extend(reminder_alerts(session, tenant, now))
    return alerts


def _privileged_grants(session: Session, tenant: Tenant) -> list[Alert]:
    """Privileged grants that appeared after the last review covering them."""
    snapshot = latest_snapshot(session, tenant)
    reviews = completed_reviews(session, tenant)
    if snapshot is None or not reviews:
        return []
    out = []
    for grant in snapshot_grant_facts(session, snapshot, tenant.redaction_salt):
        if not grant.privileged:
            continue
        row = coverage_of(grant, reviews)
        if row.status != "unreviewed" or row.campaign_id is None:
            continue
        how = ASSIGNMENT_WORDS.get(grant.assignment_type, grant.assignment_type)
        out.append(
            Alert(
                key=f"privileged-grant:{grant.fingerprint}",
                kind="privileged_grant",
                title=f"{grant.principal.label}: {grant.resource_name} ({how})",
                detail=f"{row.reason} Seen in the identity snapshot of {_day(snapshot.taken_at)}.",
                link="/access/campaigns",
                occurred_at=_aware(snapshot.taken_at),
            )
        )
    return out


def _expiring_credentials(session: Session, tenant: Tenant) -> list[Alert]:
    snapshot = latest_snapshot(session, tenant)
    if snapshot is None:
        return []
    taken = _aware(snapshot.taken_at)
    seen: set[str] = set()
    out = []
    for grant in snapshot_grant_facts(session, snapshot, tenant.redaction_salt):
        principal = grant.principal
        if principal.kind != "service_principal" or principal.key in seen:
            continue
        seen.add(principal.key)
        ends = expiring_credential(principal, taken)
        if ends is None:
            continue
        out.append(
            Alert(
                key=f"credential:{principal.key}:{ends.date().isoformat()}",
                kind="expiring_credential",
                title=f"{principal.label}: a credential expires on {_day(ends)}",
                detail="Renew it or remove the app before then, or whatever uses it stops working.",
                link="/access/snapshots",
                occurred_at=ends,
            )
        )
    return out


# ------------------------------------------------------------------ channels


def channel_view(channel: AlertChannel, last: AlertDelivery | None) -> dict[str, Any]:
    return {
        "id": channel.id,
        "name": channel.name,
        "kind": channel.kind,
        "urlHint": url_hint(channel.url),
        "kinds": [k for k in ALERT_KINDS if k in (channel.kinds or [])],
        "enabled": channel.enabled,
        "createdAt": channel.created_at,
        "lastDelivery": None
        if last is None
        else {
            "attemptedAt": last.attempted_at,
            "status": last.status,
            "alertCount": last.alert_count,
            "httpStatus": last.http_status,
            "error": last.error,
        },
    }


def last_delivery(session: Session, channel: AlertChannel) -> AlertDelivery | None:
    return session.scalar(
        select(AlertDelivery)
        .where(AlertDelivery.channel_id == channel.id)
        .order_by(AlertDelivery.attempted_at.desc())
        .limit(1)
    )


def channels(session: Session, tenant: Tenant) -> list[AlertChannel]:
    return list(
        session.scalars(
            select(AlertChannel)
            .where(AlertChannel.tenant_id == tenant.id)
            .order_by(AlertChannel.created_at)
        )
    )


def _clean_kinds(kinds: list[str]) -> list[str]:
    unknown = [k for k in kinds if k not in ALERT_KINDS]
    if unknown:
        raise AlertProblem(f"Unknown alert kind: {', '.join(unknown)}.")
    if not kinds:
        raise AlertProblem("Choose at least one kind of alert for this channel.")
    return [k for k in ALERT_KINDS if k in kinds]


def add_channel(
    session: Session,
    tenant: Tenant,
    *,
    name: str,
    kind: str,
    url: str,
    kinds: list[str],
    data_dir: Path,
    actor: str,
) -> AlertChannel:
    name = " ".join(name.split())
    if not name or len(name) > NAME_MAX:
        raise AlertProblem(f"Name the channel (1 to {NAME_MAX} characters).")
    if kind not in ("generic", "teams"):
        raise AlertProblem("Choose a generic webhook or Microsoft Teams.")
    channel = AlertChannel(
        tenant_id=tenant.id,
        name=name,
        kind=kind,
        url=check_url(url, kind),
        kinds=_clean_kinds(kinds),
        enabled=True,
    )
    session.add(channel)
    session.flush()
    ledger.append(
        session,
        entry_type="alert_channel.created",
        # Never the URL itself: it is a secret.
        payload={
            "channelId": str(channel.id),
            "name": name,
            "kind": kind,
            "host": url_hint(channel.url),
            "kinds": channel.kinds,
        },
        actor=actor,
        data_dir=data_dir,
        tenant_id=tenant.id,
    )
    session.commit()
    return channel


def get_channel(session: Session, tenant: Tenant, channel_id: uuid.UUID) -> AlertChannel:
    channel = session.get(AlertChannel, channel_id)
    if channel is None or channel.tenant_id != tenant.id:
        raise AlertProblem("That alert channel doesn't exist. Refresh the page.")
    return channel


def update_channel(
    session: Session,
    channel: AlertChannel,
    *,
    kinds: list[str] | None = None,
    enabled: bool | None = None,
) -> AlertChannel:
    if kinds is not None:
        channel.kinds = _clean_kinds(kinds)
    if enabled is not None:
        channel.enabled = enabled
    channel.updated_at = datetime.now(UTC)
    session.commit()
    return channel


def remove_channel(
    session: Session, tenant: Tenant, channel: AlertChannel, *, data_dir: Path, actor: str
) -> None:
    ledger.append(
        session,
        entry_type="alert_channel.removed",
        payload={"channelId": str(channel.id), "name": channel.name, "kind": channel.kind},
        actor=actor,
        data_dir=data_dir,
        tenant_id=tenant.id,
    )
    session.delete(channel)
    session.commit()


# ------------------------------------------------------------------ delivery


@dataclass(frozen=True)
class Delivery:
    channel_id: uuid.UUID
    channel_name: str
    status: str  # sent | failed | test | nothing_new
    alert_count: int
    http_status: int | None = None
    error: str | None = None


def _post(
    url: str, payload: dict[str, Any], transport: httpx.BaseTransport | None
) -> tuple[int | None, str | None]:
    """POST once, no redirects. Returns (HTTP status, error message)."""
    try:
        with httpx.Client(
            timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=transport
        ) as client:
            response = client.post(
                url, json=payload, headers={"User-Agent": "Adjudicator-alerts/1"}
            )
    except httpx.TimeoutException:
        return None, f"The webhook didn't answer within {TIMEOUT_SECONDS:.0f} seconds."
    except httpx.HTTPError as error:
        # The error text can contain the URL (a secret), so only its type is kept.
        return None, f"Couldn't reach the webhook ({type(error).__name__}). Check the URL."
    if 200 <= response.status_code < 300:
        return response.status_code, None
    if 300 <= response.status_code < 400:
        return response.status_code, "The webhook redirected; redirects aren't followed."
    return response.status_code, f"The webhook answered HTTP {response.status_code}."


def _record(
    session: Session,
    channel: AlertChannel,
    status: str,
    count: int,
    http_status: int | None,
    error: str | None,
) -> Delivery:
    session.add(
        AlertDelivery(
            channel_id=channel.id,
            status=status,
            alert_count=count,
            http_status=http_status,
            error=error[:300] if error else None,
        )
    )
    return Delivery(channel.id, channel.name, status, count, http_status, error)


def _sent_keys(session: Session, channel: AlertChannel) -> set[str]:
    return set(
        session.scalars(select(AlertSent.alert_key).where(AlertSent.channel_id == channel.id))
    )


def preview(
    session: Session, tenant: Tenant, now: datetime | None = None
) -> tuple[list[Alert], dict[uuid.UUID, list[str]]]:
    """Dry run: every current alert, and which keys each channel would be sent now."""
    alerts = current_alerts(session, tenant, now)
    pending = {
        channel.id: [a.key for a in new_alerts(alerts, channel.kinds, _sent_keys(session, channel))]
        for channel in channels(session, tenant)
        if channel.enabled
    }
    return alerts, pending


def dispatch(
    session: Session,
    tenant: Tenant,
    *,
    public_url: str = "",
    now: datetime | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[Delivery]:
    """Send each enabled channel the alerts it hasn't had yet, as one digest."""
    active = [c for c in channels(session, tenant) if c.enabled]
    if not active:
        return []
    now = _aware(now or datetime.now(UTC))
    alerts = current_alerts(session, tenant, now)
    results = []
    for channel in active:
        fresh = new_alerts(alerts, channel.kinds, _sent_keys(session, channel))
        if not fresh:
            results.append(Delivery(channel.id, channel.name, "nothing_new", 0))
            continue
        payload = payload_for(
            channel.kind, tenant.display_name, fresh, sent_at=now, public_url=public_url
        )
        http_status, error = _post(channel.url, payload, transport)
        if error is None:
            for alert in fresh:
                session.add(AlertSent(channel_id=channel.id, alert_key=alert.key, sent_at=now))
            results.append(_record(session, channel, "sent", len(fresh), http_status, None))
        else:
            # Nothing is marked as sent, so the next dispatch tries again.
            results.append(_record(session, channel, "failed", len(fresh), http_status, error))
        session.commit()
    return results


def send_test(
    session: Session,
    tenant: Tenant,
    channel: AlertChannel,
    *,
    public_url: str = "",
    transport: httpx.BaseTransport | None = None,
) -> Delivery:
    """Post a clearly marked test message. Nothing is marked as sent."""
    payload = payload_for(
        channel.kind,
        tenant.display_name,
        [TEST_ALERT],
        sent_at=datetime.now(UTC),
        public_url=public_url,
        test=True,
    )
    http_status, error = _post(channel.url, payload, transport)
    delivery = _record(
        session, channel, "test" if error is None else "failed", 1, http_status, error
    )
    session.commit()
    return delivery


def dispatch_quietly(session: Session, tenant: Tenant, public_url: str = "") -> None:
    """Dispatch after an import or snapshot; a failure is logged, never raised."""
    try:
        if not any(c.enabled for c in channels(session, tenant)):
            return
        dispatch(session, tenant, public_url=public_url)
    except Exception:
        session.rollback()
        log.exception("Alert dispatch failed for tenant %s", tenant.id)
