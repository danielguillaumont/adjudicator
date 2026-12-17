"""Alerts: what is worth telling the owner, and how it is posted. Pure module.

Alerts are computed from state (drift, rulings, coverage, campaigns, app
credentials), each with a stable key so it is delivered once per channel.
Payloads carry redacted data only: people as ``user-...`` tokens, names
already passed through redaction. Webhook URLs are secrets: they are never
logged, never ledgered and only shown as a hint.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal
from urllib.parse import urlsplit

AlertKind = Literal[
    "drift",
    "stale_ruling",
    "privileged_grant",
    "overdue_campaign",
    "expiring_credential",
    "document_review",
]
ALERT_KINDS: Final[tuple[AlertKind, ...]] = (
    "privileged_grant",
    "drift",
    "stale_ruling",
    "overdue_campaign",
    "expiring_credential",
    "document_review",
)
KIND_LABELS: Final[dict[str, str]] = {
    "privileged_grant": "New privileged access since the last access review",
    "drift": "Checks that got worse (drift)",
    "stale_ruling": "Stale rulings (attestations past their review date)",
    "overdue_campaign": "Overdue access reviews",
    "expiring_credential": "App credentials expiring within 30 days",
    "document_review": "Policy documents due for review within 30 days or overdue",
    "test": "Test alert",
}
DIGEST_LIMIT: Final = 20
MAX_URL_LENGTH: Final = 2000
LOOPBACK_HOSTS: Final = frozenset({"localhost"})


class AlertProblem(ValueError):
    """A specific, user-facing reason a channel or URL is refused."""


@dataclass(frozen=True)
class Alert:
    key: str  # stable: an alert is delivered once per channel
    kind: str
    title: str
    detail: str
    link: str  # a path in the web app
    occurred_at: datetime | None = None


def _is_loopback(host: str) -> bool:
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_url(url: str, kind: str) -> str:
    """The webhook URL, trimmed, or AlertProblem with what to fix.

    HTTPS is required. Plain HTTP is allowed only to this machine (a local
    receiver, or a test server). No credentials in the URL, no redirects later.
    """
    url = url.strip()
    if not url:
        raise AlertProblem("Paste the webhook URL.")
    if len(url) > MAX_URL_LENGTH:
        raise AlertProblem(f"The URL is longer than {MAX_URL_LENGTH} characters.")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port
    except ValueError:
        raise AlertProblem("That isn't a valid URL.") from None
    if parts.scheme not in ("https", "http") or not host:
        raise AlertProblem("The URL must start with https://.")
    if parts.username or parts.password:
        raise AlertProblem("Remove the user name or password from the URL.")
    if parts.scheme == "http" and not _is_loopback(host):
        raise AlertProblem("Use https://. Plain http:// is allowed only to 127.0.0.1 or localhost.")
    if kind == "teams" and parts.scheme != "https":
        raise AlertProblem(
            "Microsoft Teams webhook URLs start with https://. Copy the URL from the "
            "Workflows app ('Post to a channel when a webhook request is received')."
        )
    return url


def url_hint(url: str) -> str:
    """What the API shows of a stored URL: scheme and host only."""
    try:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.hostname}/…" if parts.hostname else "(invalid URL)"
    except ValueError:
        return "(invalid URL)"


def link_for(path: str, public_url: str) -> str:
    base = public_url.strip().rstrip("/")
    return f"{base}{path}" if base else path


def new_alerts(alerts: Iterable[Alert], kinds: Iterable[str], sent: set[str]) -> list[Alert]:
    """Alerts of the channel's kinds that it hasn't been sent yet, in a stable order."""
    wanted = set(kinds)
    seen: set[str] = set()
    fresh = []
    for alert in alerts:
        if alert.kind in wanted and alert.key not in sent and alert.key not in seen:
            seen.add(alert.key)
            fresh.append(alert)
    return fresh


def _headline(count: int, tenant_name: str, test: bool) -> str:
    if test:
        return f"Test alert from Adjudicator for {tenant_name}"
    plural = "s" if count != 1 else ""
    return f"{count} new alert{plural} for {tenant_name}"


def generic_payload(
    tenant_name: str,
    alerts: Sequence[Alert],
    *,
    sent_at: datetime,
    public_url: str = "",
    test: bool = False,
) -> dict[str, Any]:
    """JSON for a generic webhook (documented in docs/alerts.md)."""
    shown = list(alerts[:DIGEST_LIMIT])
    return {
        "source": "adjudicator",
        "schemaVersion": 1,
        "test": test,
        "tenant": tenant_name,
        "sentAt": sent_at.isoformat(),
        "summary": _headline(len(alerts), tenant_name, test),
        "alerts": [
            {
                "key": a.key,
                "kind": a.kind,
                "kindLabel": KIND_LABELS.get(a.kind, a.kind),
                "title": a.title,
                "detail": a.detail,
                "link": link_for(a.link, public_url),
                "occurredAt": a.occurred_at.isoformat() if a.occurred_at else None,
            }
            for a in shown
        ],
        "notShown": max(0, len(alerts) - len(shown)),
    }


def teams_payload(
    tenant_name: str,
    alerts: Sequence[Alert],
    *,
    sent_at: datetime,
    public_url: str = "",
    test: bool = False,
) -> dict[str, Any]:
    """An Adaptive Card message for a Microsoft Teams Workflows webhook."""
    shown = list(alerts[:DIGEST_LIMIT])
    body: list[dict[str, Any]] = [
        {
            "type": "TextBlock",
            "text": _headline(len(alerts), tenant_name, test),
            "weight": "Bolder",
            "size": "Medium",
            "wrap": True,
        }
    ]
    for alert in shown:
        body.append(
            {
                "type": "TextBlock",
                "text": KIND_LABELS.get(alert.kind, alert.kind),
                "isSubtle": True,
                "spacing": "Medium",
                "wrap": True,
            }
        )
        body.append({"type": "TextBlock", "text": alert.title, "weight": "Bolder", "wrap": True})
        body.append({"type": "TextBlock", "text": alert.detail, "wrap": True, "spacing": "None"})
    if len(alerts) > len(shown):
        body.append(
            {
                "type": "TextBlock",
                "text": f"And {len(alerts) - len(shown)} more. Open Adjudicator to see them all.",
                "wrap": True,
            }
        )
    body.append(
        {
            "type": "TextBlock",
            "text": f"Sent {sent_at.strftime('%d %b %Y %H:%M')} UTC. Redacted: people appear "
            "as tokens.",
            "isSubtle": True,
            "size": "Small",
            "wrap": True,
        }
    )
    card: dict[str, Any] = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.2",
        "body": body,
    }
    if public_url.strip() and shown:
        card["actions"] = [
            {
                "type": "Action.OpenUrl",
                "title": "Open in Adjudicator",
                "url": link_for(shown[0].link if len(shown) == 1 else "/", public_url),
            }
        ]
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}
        ],
    }


def payload_for(
    kind: str,
    tenant_name: str,
    alerts: Sequence[Alert],
    *,
    sent_at: datetime,
    public_url: str = "",
    test: bool = False,
) -> dict[str, Any]:
    build = teams_payload if kind == "teams" else generic_payload
    return build(tenant_name, alerts, sent_at=sent_at, public_url=public_url, test=test)


TEST_ALERT: Final = Alert(
    key="test",
    kind="test",
    title="This is a test from Adjudicator",
    detail="If you can read this, the channel works. Real alerts list new privileged "
    "access, drift, stale rulings, overdue access reviews and expiring app credentials.",
    link="/alerts",
)
