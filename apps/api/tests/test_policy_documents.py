"""Policy documents with review cadences (v5 M4)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.alerts_store import current_alerts
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.dockets import framework_dockets, get_framework, record_ruling
from adjudicator.documents import DocumentProblem, cadence_words, parse_cadence, review_state
from adjudicator.documents_store import overview, record_review, register
from adjudicator.frameworks import sync_catalogs
from adjudicator.models import LedgerEntry, PolicyDocument, Tenant
from adjudicator.status import ManualEvidence, compute_status

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


# ----------------------------------------------------------------- pure


def test_cadences_and_states() -> None:
    assert parse_cadence("annually") == 365 and parse_cadence("Quarterly") == 91
    assert parse_cadence("120") == 120 and cadence_words(120) == "every 120 days"
    for bad in ("weekly", 7, 5000, "soon"):
        with pytest.raises(DocumentProblem, match="cadence"):
            parse_cadence(bad)
    last = datetime(2025, 10, 30, tzinfo=UTC)
    assert review_state(last, 365, datetime(2026, 9, 1, tzinfo=UTC)).state == "current"
    soon = review_state(last, 365, datetime(2026, 10, 15, tzinfo=UTC))
    assert (soon.state, soon.label, soon.reason) == (
        "due_soon",
        "Due soon",
        "is due for review on 2026-10-30",
    )
    late = review_state(last, 365, NOW)
    assert (late.state, late.reason) == ("overdue", "was due for review on 2026-10-30")


def test_an_overdue_document_makes_the_control_stale_with_the_reason() -> None:
    due = datetime(2026, 10, 30, tzinfo=UTC)
    doc = ManualEvidence("a" * 64, "Information security policy", due - timedelta(days=365), due)
    before = compute_status([], at=due - timedelta(days=1), freshness_days=7, manual=[doc])
    assert (before.status, before.stale, before.stale_reasons) == ("partial", False, ())
    after = compute_status([], at=NOW, freshness_days=7, manual=[doc])
    assert after.status == "partial" and after.stale  # Stale is the overlay; status stays
    assert after.stale_reasons == (
        "Policy document “Information security policy” was due for review on 2026-10-30.",
    )


# ---------------------------------------------------------------- store


def _db(engine: Engine, data_dir: Path) -> tuple[Session, Tenant]:
    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    tenant = session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()
    return session, tenant


def test_demo_documents_states_ledger_and_dockets(engine: Engine, data_dir: Path) -> None:
    session, tenant = _db(engine, data_dir)
    assert demo.seed_documents(session, data_dir) == 3
    assert demo.seed_documents(session, data_dir) == 0  # idempotent
    rows = overview(session, tenant, NOW)
    assert [(r["title"], r["state"]) for r in rows] == [
        ("Information security policy", "overdue"),
        ("Access control standard", "due_soon"),
        ("Acceptable use policy", "current"),
    ]
    assert rows[0]["reason"] == "“Information security policy” was due for review on 2026-10-30."
    assert rows[0]["version"] == "3.1" and len(rows[0]["reviews"]) == 2
    types = [e.entry_type for e in session.scalars(select(LedgerEntry))]
    assert types.count("document.registered") == 3 and types.count("document.reviewed") == 2

    nist = get_framework(session, "nist-csf-2")
    by_ref = {d.control.ref: d for d in framework_dockets(session, tenant, nist, NOW)}
    gv = by_ref["GV.PO-01"]
    assert gv.status.stale and any(
        "Information security policy" in r for r in gv.status.stale_reasons
    )
    # On 1 October the same document was current: not stale.
    early = {
        d.control.ref: d
        for d in framework_dockets(session, tenant, nist, datetime(2026, 10, 1, tzinfo=UTC))
    }
    assert not early["GV.PO-01"].status.stale

    # A ruling made now isn't immediately stale: documents count in its fingerprint.
    control = gv.control
    record_ruling(
        session,
        tenant=tenant,
        framework=nist,
        control=control,
        decision="effective",
        note="Reviewed.",
        freshness_days=90,
        actor="tests",
        data_dir=data_dir,
    )
    fresh = {d.control.ref: d for d in framework_dockets(session, tenant, nist, datetime.now(UTC))}
    assert (
        fresh["GV.PO-01"].ruling is not None and fresh["GV.PO-01"].ruling.state.status == "current"
    )

    # Reviewing it again clears the staleness from that moment.
    document = session.scalars(
        select(PolicyDocument).where(PolicyDocument.title == "Information security policy")
    ).one()
    record_review(
        session,
        document,
        reviewer="Practice manager (fictional)",
        version="3.2",
        note="Annual review.",
        reviewed_at=NOW,
        actor="tests",
        data_dir=data_dir,
        now=NOW,
    )
    later = {
        d.control.ref: d for d in framework_dockets(session, tenant, nist, NOW + timedelta(hours=1))
    }
    assert not any(
        "Information security policy" in r for r in later["GV.PO-01"].status.stale_reasons
    )
    with pytest.raises(DocumentProblem, match="in order"):
        record_review(
            session,
            document,
            reviewer="x",
            version="3.0",
            reviewed_at=NOW - timedelta(days=400),
            actor="tests",
            data_dir=data_dir,
            now=NOW,
        )
    with pytest.raises(DocumentProblem, match="future"):
        record_review(
            session,
            document,
            reviewer="x",
            version="9",
            reviewed_at=NOW + timedelta(days=1),
            actor="tests",
            data_dir=data_dir,
            now=NOW,
        )


def test_register_refuses_with_reasons(engine: Engine, data_dir: Path) -> None:
    session, tenant = _db(engine, data_dir)
    base = {
        "tenant": tenant,
        "title": "Backup policy",
        "owner": "IT lead (fictional)",
        "review_every_days": 365,
        "last_reviewed_at": NOW - timedelta(days=10),
        "version": "1.0",
        "actor": "tests",
        "data_dir": data_dir,
        "now": NOW,
    }
    with pytest.raises(DocumentProblem, match="at least one control"):
        register(session, controls=[], **base)  # type: ignore[arg-type]
    with pytest.raises(DocumentProblem, match="has no control"):
        register(session, controls=[("nist-csf-2", "XX.99")], **base)  # type: ignore[arg-type]
    register(session, controls=[("nist-csf-2", "PR.DS-11")], **base)  # type: ignore[arg-type]
    with pytest.raises(DocumentProblem, match="already has a document"):
        register(session, controls=[("nist-csf-2", "PR.DS-11")], **base)  # type: ignore[arg-type]


def test_reminders_go_through_alert_channels(engine: Engine, data_dir: Path) -> None:
    session, tenant = _db(engine, data_dir)
    demo.seed_documents(session, data_dir)
    reminders = [a for a in current_alerts(session, tenant, NOW) if a.kind == "document_review"]
    assert [a.title for a in reminders] == [
        "“Access control standard” is due for review on 2026-12-15",
        "“Information security policy” was due for review on 2026-10-30",
    ]
    assert all(a.link == "/documents" for a in reminders)
    # Keys change with the state and due date, so "due soon" and "overdue" each send once.
    keys = {a.key for a in reminders}
    assert any(k.endswith(":2026-12-15:due_soon") for k in keys)
    assert any(k.endswith(":2026-10-30:overdue") for k in keys)


# ---------------------------------------------------------- API, writ, CLI


def test_api_lists_creates_and_reviews(client: TestClient, engine: Engine, data_dir: Path) -> None:
    _db(engine, data_dir)
    created = client.post(
        "/api/documents",
        json={
            "title": "Incident response plan",
            "owner": "IT lead (fictional)",
            "location": "SharePoint > Policies (fictional)",
            "reviewEvery": "annually",
            "version": "1.0",
            "lastReviewedAt": "2026-11-01T00:00:00Z",
            "controls": [{"framework": "nist-csf-2", "ref": "RS.MA-01"}],
        },
    )
    assert created.status_code == 201, created.text
    doc = created.json()["document"]
    assert doc["state"] == "current" and doc["cadence"] == "annually"
    assert doc["controls"][0]["ref"] == "RS.MA-01"
    reviewed = client.post(
        f"/api/documents/{doc['id']}/reviews",
        json={"reviewer": "IT lead (fictional)", "version": "1.1", "note": "Tabletop exercise."},
    )
    assert reviewed.status_code == 200 and reviewed.json()["document"]["version"] == "1.1"
    listed = client.get("/api/documents").json()["documents"]
    assert [d["title"] for d in listed] == ["Incident response plan"]
    bad = client.post(
        "/api/documents",
        json={
            "title": "Weekly checklist",
            "owner": "IT lead (fictional)",
            "reviewEvery": "weekly",
            "version": "1",
            "lastReviewedAt": "2026-11-01T00:00:00Z",
            "controls": [{"framework": "nist-csf-2", "ref": "RS.MA-01"}],
        },
    )
    assert bad.status_code == 422 and "cadence" in bad.json()["detail"]
    missing = client.post(
        "/api/documents/00000000-0000-0000-0000-000000000000/reviews",
        json={"reviewer": "r", "version": "1"},
    )
    assert missing.status_code == 404


def test_writ_carries_documents(engine: Engine, data_dir: Path) -> None:
    from adjudicator.writ import export_writ, parse_period

    session, tenant = _db(engine, data_dir)
    demo.seed_documents(session, data_dir)
    exported = export_writ(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=get_framework(session, "nist-csf-2"),
        period=parse_period("2026-09-01", "2026-11-29", today=datetime(2026, 11, 30).date()),
        include_raw=False,
        actor="tests",
        now=NOW,
    )
    with zipfile.ZipFile(io.BytesIO(exported.data)) as archive:
        docs = json.loads(archive.read("documents/policy-documents.json"))
        summary_html = archive.read("summary.html").decode("utf-8")
    states = {d["title"]: d["state"] for d in docs["documents"]}
    assert states["Information security policy"] == "overdue"
    acs = next(d for d in docs["documents"] if d["title"] == "Access control standard")
    assert [r["version"] for r in acs["reviewsInPeriod"]] == ["2.0"]
    assert 'id="policy-documents"' in summary_html and "Information security policy" in summary_html


def test_cli_list_and_review(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main

    session, _ = _db(engine, data_dir)
    demo.seed_documents(session, data_dir)
    assert main(["documents", "list", "--fail-on-overdue"]) == 1
    assert (
        main(
            [
                "documents",
                "review",
                "--title",
                "Information security policy",
                "--reviewer",
                "Practice manager (fictional)",
                "--version",
                "3.2",
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "documents",
                "review",
                "--title",
                "Access control standard",
                "--reviewer",
                "IT lead (fictional)",
                "--version",
                "2.1",
            ]
        )
        == 0
    )
    assert main(["documents", "list", "--fail-on-overdue"]) == 0
    assert (
        main(["documents", "review", "--title", "Nope", "--reviewer", "r", "--version", "1"]) == 1
    )
    out = capsys.readouterr().out
    assert "Overdue" in out and "recorded in the ledger" in out
