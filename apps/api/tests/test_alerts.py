"""Alerts: what is raised, the payloads (redacted), and delivery to a local mock webhook."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_identity import raw_snapshot
from test_remediation_store import _forbidden, _tenant

from adjudicator import cli
from adjudicator.alerts import (
    Alert,
    AlertProblem,
    check_url,
    generic_payload,
    new_alerts,
    teams_payload,
    url_hint,
)
from adjudicator.alerts_store import add_channel, current_alerts, dispatch, preview, send_test
from adjudicator.identity_store import store_snapshot
from adjudicator.models import AlertDelivery, AlertSent, LedgerEntry, ReviewCampaign

NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
TENANT_NAME = "Harbourline Dental Group (fictional)"


# ------------------------------------------------------------------ a local mock webhook


class MockWebhook:
    """A real HTTP server on 127.0.0.1 that records what it is sent."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.status = 200
        self.location: str | None = None
        hook = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                hook.received.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": json.loads(self.rfile.read(length) or b"null"),
                    }
                )
                self.send_response(hook.status)
                if hook.location:
                    self.send_header("Location", hook.location)
                self.send_header("Content-Length", "1")
                self.end_headers()
                self.wfile.write(b"1")

            def log_message(self, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook/secret-signature"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def webhook() -> Iterator[MockWebhook]:
    hook = MockWebhook()
    yield hook
    hook.close()


# ------------------------------------------------------------------ pure


def test_urls_must_be_https_except_to_this_machine() -> None:
    assert check_url(" https://hooks.example/x ", "generic") == "https://hooks.example/x"
    assert check_url("http://127.0.0.1:9000/x", "generic")
    assert check_url("http://localhost/x", "generic")
    for bad, message in [
        ("", "Paste the webhook URL."),
        ("ftp://hooks.example/x", "must start with https://"),
        ("http://hooks.example/x", "Plain http:// is allowed only"),
        ("https://user:pw@hooks.example/x", "Remove the user name or password"),
        ("http://127.0.0.1/x", "Microsoft Teams webhook URLs start with https://"),
    ]:
        kind = "teams" if "127.0.0.1" in bad else "generic"
        with pytest.raises(AlertProblem, match=message.replace("(", r"\(")):
            check_url(bad, kind)


def test_only_the_host_of_a_url_is_ever_shown() -> None:
    hint = url_hint("https://prod.westeurope.logic.azure.com/workflows/abc?sig=SECRET")
    assert hint == "https://prod.westeurope.logic.azure.com/…" and "SECRET" not in hint


def test_each_alert_goes_to_a_channel_once_and_only_its_kinds() -> None:
    a = Alert("k1", "drift", "t", "d", "/runs")
    b = Alert("k2", "privileged_grant", "t", "d", "/access/campaigns")
    assert new_alerts([a, b, a], ["drift"], set()) == [a]
    assert new_alerts([a, b], ["drift", "privileged_grant"], {"k1"}) == [b]


def test_payloads_are_a_digest_with_a_limit() -> None:
    alerts = [Alert(f"k{i}", "drift", f"Check {i}", "d", "/runs") for i in range(25)]
    generic = generic_payload(TENANT_NAME, alerts, sent_at=NOW, public_url="https://adj.example")
    assert generic["summary"] == f"25 new alerts for {TENANT_NAME}"
    assert len(generic["alerts"]) == 20 and generic["notShown"] == 5
    assert generic["alerts"][0]["link"] == "https://adj.example/runs"
    teams = teams_payload(TENANT_NAME, alerts, sent_at=NOW)
    attachment = teams["attachments"][0]
    assert teams["type"] == "message"
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    card = attachment["content"]
    assert card["type"] == "AdaptiveCard" and card["version"] == "1.2"
    texts = [block["text"] for block in card["body"]]
    assert "And 5 more. Open Adjudicator to see them all." in texts


# ------------------------------------------------------------------ what is raised


def test_the_day_70_global_admin_is_new_privileged_access_since_the_review(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    session, _campaign = day45_review
    tenant = _tenant(session)
    assert [a for a in current_alerts(session, tenant, NOW) if a.kind == "privileged_grant"] == []
    store_snapshot(session, tenant=tenant, raw=raw_snapshot(88), data_dir=data_dir, actor="t")
    grants = [a for a in current_alerts(session, tenant, NOW) if a.kind == "privileged_grant"]
    titles = [a.title for a in grants]
    assert any(t.endswith(": Global Administrator (active role)") for t in titles), titles
    for alert in grants:
        assert (
            alert.title.startswith("user-") or alert.title.startswith("id-") or ":" in alert.title
        )
        assert "Appeared after the access review completed on 20 Oct 2026." in alert.detail


def test_alerts_carry_no_raw_identities(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    session, _campaign = day45_review
    tenant = _tenant(session)
    store_snapshot(session, tenant=tenant, raw=raw_snapshot(88), data_dir=data_dir, actor="t")
    alerts = current_alerts(session, tenant, NOW)
    kinds = {a.kind for a in alerts}
    assert {"privileged_grant", "expiring_credential"} <= kinds, kinds
    text = json.dumps(generic_payload(TENANT_NAME, alerts, sent_at=NOW)) + json.dumps(
        teams_payload(TENANT_NAME, alerts, sent_at=NOW)
    )
    leaked = sorted(v for v in _forbidden() if v in text)
    assert leaked == []


def test_an_overdue_review_is_an_alert(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    from adjudicator.access_review import Scope
    from adjudicator.campaigns import create_campaign

    session, _campaign = day45_review
    tenant = _tenant(session)
    create_campaign(
        session,
        tenant=tenant,
        name="Guest review",
        reviewers=None,
        scope=Scope(frozenset({"guests"}), frozenset()),
        due_at=datetime(2026, 11, 1, tzinfo=UTC),
        actor="t",
        data_dir=data_dir,
        now=datetime(2026, 10, 25, tzinfo=UTC),
    )
    overdue = [a for a in current_alerts(session, tenant, NOW) if a.kind == "overdue_campaign"]
    assert [a.title for a in overdue] == ["Guest review is overdue"]
    assert overdue[0].detail.startswith("It was due on 01 Nov 2026. 0 of ")


# ------------------------------------------------------------------ delivery


def _with_88(day45_review: tuple[Session, ReviewCampaign], data_dir: Path) -> Session:
    session, _campaign = day45_review
    store_snapshot(
        session, tenant=_tenant(session), raw=raw_snapshot(88), data_dir=data_dir, actor="t"
    )
    return session


def test_new_alerts_are_delivered_once(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path, webhook: MockWebhook
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    add_channel(
        session,
        tenant,
        name="Ops",
        kind="generic",
        url=webhook.url,
        kinds=["privileged_grant"],
        data_dir=data_dir,
        actor="t",
    )
    first = dispatch(session, tenant, now=NOW)
    assert [d.status for d in first] == ["sent"] and first[0].alert_count >= 1
    assert len(webhook.received) == 1
    body = webhook.received[0]["body"]
    assert body["source"] == "adjudicator" and body["test"] is False
    assert {a["kind"] for a in body["alerts"]} == {"privileged_grant"}
    assert webhook.received[0]["headers"]["Content-Type"] == "application/json"
    second = dispatch(session, tenant, now=NOW)
    assert [d.status for d in second] == ["nothing_new"] and len(webhook.received) == 1


def test_a_failed_delivery_is_retried_next_time(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path, webhook: MockWebhook
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    add_channel(
        session,
        tenant,
        name="Ops",
        kind="generic",
        url=webhook.url,
        kinds=["privileged_grant"],
        data_dir=data_dir,
        actor="t",
    )
    webhook.status = 500
    failed = dispatch(session, tenant, now=NOW)
    assert failed[0].status == "failed" and failed[0].error == "The webhook answered HTTP 500."
    assert session.scalars(select(AlertSent)).first() is None
    webhook.status = 200
    assert dispatch(session, tenant, now=NOW)[0].status == "sent"
    assert len(webhook.received) == 2


def test_redirects_are_not_followed(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path, webhook: MockWebhook
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    add_channel(
        session,
        tenant,
        name="Ops",
        kind="generic",
        url=webhook.url,
        kinds=["privileged_grant"],
        data_dir=data_dir,
        actor="t",
    )
    webhook.status, webhook.location = 307, "http://127.0.0.1:1/elsewhere"
    result = dispatch(session, tenant, now=NOW)[0]
    assert result.status == "failed" and "redirects aren't followed" in (result.error or "")
    assert len(webhook.received) == 1


def test_an_unreachable_webhook_never_leaks_its_url(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    url = "http://127.0.0.1:9/hook/secret-signature"
    add_channel(
        session,
        tenant,
        name="Ops",
        kind="generic",
        url=url,
        kinds=["privileged_grant"],
        data_dir=data_dir,
        actor="t",
    )
    result = dispatch(session, tenant, now=NOW)[0]
    assert result.status == "failed" and "secret-signature" not in (result.error or "")
    stored = session.scalars(select(AlertDelivery)).one()
    assert "secret-signature" not in (stored.error or "")


def test_the_test_button_sends_a_marked_test_and_marks_nothing(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path, webhook: MockWebhook
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    channel = add_channel(
        session,
        tenant,
        name="Teams",
        kind="generic",
        url=webhook.url,
        kinds=["privileged_grant"],
        data_dir=data_dir,
        actor="t",
    )
    assert send_test(session, tenant, channel).status == "test"
    body = webhook.received[0]["body"]
    assert body["test"] is True and body["summary"].startswith("Test alert from Adjudicator")
    assert session.scalars(select(AlertSent)).first() is None
    _alerts, pending = preview(session, tenant)
    assert pending[channel.id]  # the real alerts are still to be sent


def test_disabled_channels_and_dry_runs_send_nothing(
    day45_review: tuple[Session, ReviewCampaign],
    data_dir: Path,
    webhook: MockWebhook,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    add_channel(
        session,
        tenant,
        name="Ops",
        kind="generic",
        url=webhook.url,
        kinds=["privileged_grant"],
        data_dir=data_dir,
        actor="t",
    )
    assert cli.main(["alerts", "run", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Dry run: nothing was sent." in out and "Channel 'Ops' (generic):" in out
    assert webhook.received == []
    assert cli.main(["alerts", "run"]) == 0
    assert "sent" in capsys.readouterr().out and len(webhook.received) == 1


# ------------------------------------------------------------------ over HTTP


def test_the_api_never_returns_or_ledgers_the_url(
    day45_review: tuple[Session, ReviewCampaign],
    data_dir: Path,
    client: TestClient,
    webhook: MockWebhook,
) -> None:
    session = _with_88(day45_review, data_dir)
    tenant = _tenant(session)
    created = client.post(
        f"/api/alerts/channels?tenantId={tenant.id}",
        json={"name": "Ops", "kind": "generic", "url": webhook.url, "kinds": ["privileged_grant"]},
    )
    assert created.status_code == 201, created.text
    channel = created.json()
    assert channel["urlHint"] == "http://127.0.0.1/…"
    view = client.get(f"/api/alerts?tenantId={tenant.id}").json()
    assert "secret-signature" not in json.dumps(view)
    pending = [a for a in view["alerts"] if channel["id"] in a["pendingFor"]]
    assert pending and all(a["kind"] == "privileged_grant" for a in pending)
    tested = client.post(f"/api/alerts/channels/{channel['id']}/test?tenantId={tenant.id}")
    assert tested.json()["status"] == "test"
    sent = client.post(f"/api/alerts/dispatch?tenantId={tenant.id}").json()
    assert [r["status"] for r in sent] == ["sent"]
    changed = client.put(
        f"/api/alerts/channels/{channel['id']}?tenantId={tenant.id}", json={"enabled": False}
    )
    assert changed.json()["enabled"] is False
    removed = client.delete(f"/api/alerts/channels/{channel['id']}?tenantId={tenant.id}")
    assert removed.status_code == 204
    entries = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type.startswith("alert_channel."))
    ).all()
    assert [e.entry_type for e in entries] == ["alert_channel.created", "alert_channel.removed"]
    assert all("secret-signature" not in json.dumps(e.payload) for e in entries)


def test_a_bad_channel_is_refused_with_a_reason(
    day45_review: tuple[Session, ReviewCampaign], client: TestClient
) -> None:
    session, _campaign = day45_review
    tenant = _tenant(session)
    response = client.post(
        f"/api/alerts/channels?tenantId={tenant.id}",
        json={
            "name": "Ops",
            "kind": "generic",
            "url": "http://hooks.example/x",
            "kinds": ["drift"],
        },
    )
    assert response.status_code == 422
    assert "Plain http:// is allowed only" in response.json()["detail"]
