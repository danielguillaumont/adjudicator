"""Dockets, rulings, exceptions and manual evidence (Phase 5)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.dockets import (
    DocketProblem,
    NotFound,
    add_manual_evidence,
    build_dockets,
    create_exception,
    get_control,
    get_framework,
    record_ruling,
    resolve_tenant,
)
from adjudicator.frameworks import sync_catalogs
from adjudicator.ledger import verify_database
from adjudicator.models import (
    Artifact,
    CheckResult,
    CollectionRun,
    LedgerEntry,
    Tenant,
)

BUNDLE = load_bundle(get_settings().catalog_dir)
STORY_DIR = demo.FIXTURE_DIR
PDF = b"%PDF-1.7\n% fictional policy document\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def day(n: int, hour: int = 12) -> datetime:
    """Story day n (day 1 is 2026-09-01)."""
    return datetime(2026, 9, 1, hour, tzinfo=UTC) + timedelta(days=n - 1)


@pytest.fixture
def synced(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    return session


@pytest.fixture
def tenant(synced: Session) -> Tenant:
    t = Tenant(
        display_name="Harbourline Dental Group (fictional)",
        primary_domain="harbourline.example",
        is_demo=True,
    )
    synced.add(t)
    synced.commit()
    return t


def add_run(session: Session, tenant: Tenant, when: datetime, outcomes: dict[str, str]) -> None:
    """A minimal Maester run with chosen outcomes (unit-sized; the story tests use real files)."""
    sha = hashlib.sha256(f"{tenant.id}{when.isoformat()}{outcomes}".encode()).hexdigest()
    session.add(Artifact(sha256=sha, media_type="application/json", size=1, storage_path="x"))
    run = CollectionRun(
        tenant_id=tenant.id,
        tool="maester",
        tool_version="2.1.0",
        executed_at=when,
        artifact_sha256=sha,
        parser_version="test",
    )
    session.add(run)
    session.flush()
    for ref, outcome in outcomes.items():
        session.add(CheckResult(run_id=run.id, check_ref=ref, outcome=outcome))
    session.commit()


def docket(session: Session, tenant: Tenant, framework: str, ref: str, at: datetime):  # type: ignore[no-untyped-def]
    fw = get_framework(session, framework)
    (d,) = build_dockets(session, tenant, [get_control(session, fw, ref)], at)
    return d


# ------------------------------------------------------------------ the story


@pytest.fixture
def story(synced: Session, data_dir: Path) -> Session:
    demo.seed(synced, data_dir, STORY_DIR)
    demo.seed_exceptions(synced, data_dir, STORY_DIR)
    return synced


def test_story_statuses_follow_the_fixture_timeline(story: Session) -> None:
    tenant = story.scalars(select(Tenant)).one()
    mfa = "PR.AA-03"
    # Day 31: the MFA policy is disabled; restored after three days.
    assert docket(story, tenant, "nist-csf-2", mfa, day(30)).status.status != "failing"
    failing = docket(story, tenant, "nist-csf-2", mfa, day(32))
    assert failing.status.status == "failing"
    assert any("MT.1007 failed" in r for r in failing.status.reasons)
    # Days 60-64: no runs. The SCuBA results age out and show as stale, never as fresh passes.
    outage = docket(story, tenant, "cisa-scuba", "MS.AAD.3.1v1", day(64))
    assert outage.status.stale
    assert "older than 7 days" in outage.status.stale_reasons[0]
    # Before any run there is no evidence at all.
    assert docket(story, tenant, "cisa-scuba", "MS.AAD.3.1v1", day(1, 0)).status.status == (
        "no_evidence"
    )


def test_story_exception_applies_only_while_it_is_active(story: Session) -> None:
    tenant = story.scalars(select(Tenant)).one()
    ref = "MS.AAD.1.1v1"
    before = docket(story, tenant, "cisa-scuba", ref, day(51))
    during = docket(story, tenant, "cisa-scuba", ref, day(60))
    after = docket(story, tenant, "cisa-scuba", ref, day(90))
    assert during.status.status == "excepted"
    assert "until 2026-11-21" in during.status.reasons[0]
    assert after.status.status == "failing"
    assert [e.owner_name for e in after.exceptions] == ["IT lead (fictional)"]
    assert before.active_exception is None
    # Seeding again adds nothing.
    assert demo.seed_exceptions(story, get_settings().data_dir, STORY_DIR) == 0


def test_docket_api_summary_detail_and_exceptions(client: TestClient, story: Session) -> None:
    summary = client.get("/api/dockets/cisa-scuba", params={"at": day(60).isoformat()}).json()
    assert summary["tenantName"] == "Harbourline Dental Group (fictional)"
    assert summary["counts"]["excepted"] == 1
    assert (
        sum(
            summary["counts"][s]
            for s in ("failing", "partial", "no_evidence", "excepted", "satisfied")
        )
        == 109
    )
    row = next(c for c in summary["controls"] if c["ref"] == "MS.AAD.1.1v1")
    assert row["status"]["label"] == "Excepted" and row["exceptionExpiresAt"].startswith(
        "2026-11-21"
    )

    detail = client.get(
        "/api/dockets/cisa-scuba/controls/MS.AAD.1.1v1", params={"at": day(90).isoformat()}
    ).json()
    assert detail["status"]["status"] == "failing"
    assert detail["text"].startswith("Legacy authentication SHALL be blocked")
    (check,) = detail["checks"]
    assert check["checkRef"] == "scuba:MS.AAD.1.1v1" and check["outcome"] == "fail"
    assert 1 <= len(check["history"]) <= 30
    assert [e["state"] for e in detail["exceptions"]] == ["expired"]

    overview = client.get("/api/exceptions").json()
    assert overview["active"] == [] and overview["expired"][0]["controlRef"] == "MS.AAD.1.1v1"

    # Licensed text never appears for IDs-only frameworks.
    cis = client.get("/api/dockets/cis-m365/controls/1.1.1").json()
    assert cis["text"] is None and cis["textIncluded"] is False


def test_docket_errors_are_specific(client: TestClient, synced: Session) -> None:
    assert client.get("/api/dockets/nist-csf-2").status_code == 404
    assert (
        "Import a ScubaGear or Maester run"
        in client.get("/api/dockets/nist-csf-2").json()["detail"]
    )
    for name in ("Tenant A (fictional)", "Tenant B (fictional)"):
        synced.add(Tenant(display_name=name, primary_domain="a.example", is_demo=True))
    synced.commit()
    # Without tenantId, the first tenant by name (ADR 0020).
    response = client.get("/api/dockets/nist-csf-2")
    assert response.status_code == 200 and response.json()["tenantName"] == "Tenant A (fictional)"
    tenant_id = synced.scalars(select(Tenant.id)).first()
    assert client.get("/api/dockets/nope", params={"tenantId": str(tenant_id)}).status_code == 404
    missing = client.get(
        "/api/dockets/nist-csf-2/controls/XX.00", params={"tenantId": str(tenant_id)}
    )
    assert missing.status_code == 404 and "no control 'XX.00'" in missing.json()["detail"]
    unknown = client.get("/api/dockets/nist-csf-2", params={"tenantId": str(uuid.uuid4())})
    assert unknown.status_code == 404


# ------------------------------------------------------------------ rulings


def test_ruling_goes_stale_when_the_evidence_changes(
    synced: Session, tenant: Tenant, data_dir: Path
) -> None:
    fw = get_framework(synced, "nist-csf-2")
    control = get_control(synced, fw, "PR.AA-03")
    add_run(synced, tenant, day(29), {"maester:MT.1007": "pass"})
    ruling = record_ruling(
        synced,
        tenant=tenant,
        framework=fw,
        control=control,
        decision="effective",
        note="MFA enforced for all staff (fictional).",
        freshness_days=90,
        actor="tests",
        data_dir=data_dir,
        now=day(30),
    )
    assert docket(synced, tenant, "nist-csf-2", "PR.AA-03", day(30)).ruling.state.status == (  # type: ignore[union-attr]
        "current"
    )
    # A later run with the same outcome does not make the ruling stale.
    add_run(synced, tenant, day(30, 18), {"maester:MT.1007": "pass"})
    assert docket(synced, tenant, "nist-csf-2", "PR.AA-03", day(31)).ruling.state.is_current  # type: ignore[union-attr]
    # The outcome flips: stale, and the reason names the check and the day.
    add_run(synced, tenant, day(31, 18), {"maester:MT.1007": "fail"})
    view = docket(synced, tenant, "nist-csf-2", "PR.AA-03", day(32)).ruling
    assert view is not None and view.ruling.id == ruling.id
    assert view.state.status == "stale"
    assert [r.message for r in view.state.reasons] == [
        "MT.1007 changed from pass to fail on 2026-10-01."
    ]
    # Still failing the next day: the change is still dated when it began.
    add_run(synced, tenant, day(32, 18), {"maester:MT.1007": "fail"})
    later = docket(synced, tenant, "nist-csf-2", "PR.AA-03", day(33)).ruling
    assert later is not None
    assert [r.message for r in later.state.reasons] == [
        "MT.1007 changed from pass to fail on 2026-10-01."
    ]
    # Rulings made later than the point in time are not shown.
    assert docket(synced, tenant, "nist-csf-2", "PR.AA-03", day(29)).ruling is None


def test_ruling_goes_stale_when_it_expires(synced: Session, tenant: Tenant, data_dir: Path) -> None:
    fw = get_framework(synced, "nist-csf-2")
    control = get_control(synced, fw, "GV.PO-01")
    record_ruling(
        synced,
        tenant=tenant,
        framework=fw,
        control=control,
        decision="effective",
        note="Policy approved by the practice manager (fictional).",
        freshness_days=30,
        actor="tests",
        data_dir=data_dir,
        now=day(1),
    )
    fresh = docket(synced, tenant, "nist-csf-2", "GV.PO-01", day(30)).ruling
    expired = docket(synced, tenant, "nist-csf-2", "GV.PO-01", day(31)).ruling
    assert fresh is not None and fresh.state.is_current
    assert expired is not None and [r.code for r in expired.state.reasons] == ["expired"]
    assert "30-day freshness window" in expired.state.reasons[0].message


def test_ruling_is_ledgered_without_the_note(
    synced: Session, tenant: Tenant, data_dir: Path
) -> None:
    fw = get_framework(synced, "nist-csf-2")
    control = get_control(synced, fw, "PR.AA-03")
    note = "Reviewed with the fictional IT lead."
    ruling = record_ruling(
        synced,
        tenant=tenant,
        framework=fw,
        control=control,
        decision="ineffective",
        note=note,
        freshness_days=90,
        actor="tests",
        data_dir=data_dir,
    )
    entry = synced.scalars(select(LedgerEntry).order_by(LedgerEntry.seq.desc())).first()
    assert entry is not None and entry.entry_type == "ruling.recorded"
    assert entry.payload["rulingId"] == str(ruling.id)
    assert entry.payload["evidenceFingerprint"] == ruling.evidence_fingerprint
    assert entry.payload["noteSha256"] == hashlib.sha256(note.encode()).hexdigest()
    assert note not in str(entry.payload)
    assert verify_database(synced, data_dir).ok


@pytest.mark.parametrize(
    ("decision", "note", "days", "message"),
    [
        ("maybe", "x", 90, "effective, ineffective, not_applicable"),
        ("effective", "  ", 90, "note explaining the ruling is required"),
        ("effective", "x" * 2001, 90, "too long"),
        ("effective", "ok", 0, "between 1 and 365"),
        ("effective", "ok", 366, "between 1 and 365"),
    ],
)
def test_ruling_validation(
    synced: Session,
    tenant: Tenant,
    data_dir: Path,
    decision: str,
    note: str,
    days: int,
    message: str,
) -> None:
    fw = get_framework(synced, "nist-csf-2")
    with pytest.raises(DocketProblem, match=message):
        record_ruling(
            synced,
            tenant=tenant,
            framework=fw,
            control=get_control(synced, fw, "PR.AA-03"),
            decision=decision,
            note=note,
            freshness_days=days,
            actor="tests",
            data_dir=data_dir,
        )


# ------------------------------------------------------------------ exceptions


def test_exception_validation_and_ledger(synced: Session, tenant: Tenant, data_dir: Path) -> None:
    fw = get_framework(synced, "cisa-scuba")
    control = get_control(synced, fw, "MS.AAD.1.1v1")
    now = day(52)

    def make(**overrides: object) -> object:
        args: dict[str, object] = {
            "justification": "Old scanner needs legacy auth (fictional).",
            "owner_name": "IT lead (fictional)",
            "expires_at": now + timedelta(days=30),
            "now": now,
        }
        args.update(overrides)
        return create_exception(
            synced,
            tenant=tenant,
            framework=fw,
            control=control,
            actor="tests",
            data_dir=data_dir,
            **args,  # type: ignore[arg-type]
        )

    with pytest.raises(DocketProblem, match="in the future"):
        make(expires_at=now - timedelta(days=1))
    with pytest.raises(DocketProblem, match="at most 365 days"):
        make(expires_at=now + timedelta(days=366))
    with pytest.raises(DocketProblem, match="justification is required"):
        make(justification=" ")
    with pytest.raises(DocketProblem, match="owner name is required"):
        make(owner_name="")
    exc = make(expires_at=now + timedelta(days=365))
    entry = synced.scalars(select(LedgerEntry).order_by(LedgerEntry.seq.desc())).first()
    assert entry is not None and entry.entry_type == "exception.created"
    assert entry.payload["exceptionId"] == str(exc.id)  # type: ignore[attr-defined]
    assert "IT lead" not in str(entry.payload) and "scanner" not in str(entry.payload)


def test_exception_api_changes_the_status_and_appends_to_the_ledger(
    client: TestClient, synced: Session, tenant: Tenant
) -> None:
    add_run(synced, tenant, datetime.now(UTC) - timedelta(hours=1), {"maester:MT.1007": "fail"})
    url = "/api/dockets/nist-csf-2/controls/PR.AA-03"
    assert client.get(url).json()["status"]["status"] == "failing"
    before = synced.scalar(select(func.count()).select_from(LedgerEntry))
    expires = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    body = {
        "justification": "Rollout of phishing-resistant MFA (fictional).",
        "ownerName": "IT lead (fictional)",
        "expiresAt": expires,
    }
    response = client.post(f"{url}/exceptions", json=body)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["docket"]["status"]["status"] == "excepted"
    assert "added to the ledger" in result["message"]
    assert synced.scalar(select(func.count()).select_from(LedgerEntry)) == before + 1
    ledger = client.get("/api/ledger", params={"limit": 1}).json()["entries"][0]
    assert ledger["entryType"] == "exception.created"

    too_long = {**body, "expiresAt": (datetime.now(UTC) + timedelta(days=400)).isoformat()}
    refused = client.post(f"{url}/exceptions", json=too_long)
    assert refused.status_code == 422 and "365 days" in refused.json()["detail"]
    no_header = client.post(f"{url}/exceptions", json=body, headers={"X-Adjudicator-Client": ""})
    assert no_header.status_code in (400, 403)


def test_ruling_api(client: TestClient, tenant: Tenant) -> None:
    url = "/api/dockets/nist-csf-2/controls/GV.PO-01/rulings"
    created = client.post(url, json={"decision": "effective", "note": "Signed policy (fictional)."})
    assert created.status_code == 201, created.text
    ruling = created.json()["docket"]["ruling"]
    assert ruling["decision"] == "effective" and ruling["reviewStatus"] == "current"
    assert ruling["author"] == "owner via tests"
    bad = client.post(url, json={"decision": "effective", "note": "", "freshnessDays": 90})
    assert bad.status_code == 422


# ------------------------------------------------------------------ manual evidence


def test_manual_evidence_upload(
    client: TestClient, synced: Session, tenant: Tenant, data_dir: Path
) -> None:
    url = "/api/dockets/nist-csf-2/controls/GV.PO-01/evidence"
    assert client.get("/api/dockets/nist-csf-2/controls/GV.PO-01").json()["status"]["status"] == (
        "no_evidence"
    )
    response = client.post(
        url,
        data={"title": "Information security policy v3 (fictional)"},
        files={"file": ("policy.pdf", PDF, "application/pdf")},
    )
    assert response.status_code == 201, response.text
    docket_json = response.json()["docket"]
    (item,) = docket_json["manualEvidence"]
    assert item["mediaType"] == "application/pdf" and item["kind"] == "document"
    assert item["sha256"] == hashlib.sha256(PDF).hexdigest()
    # Manual evidence alone is Partial: evidence exists, but no check has a result.
    assert docket_json["status"]["status"] == "partial"
    entry = synced.scalars(select(LedgerEntry).order_by(LedgerEntry.seq.desc())).first()
    assert entry is not None and entry.entry_type == "document.added"
    assert entry.payload["artifactSha256"] == item["sha256"]
    stored = data_dir / "artifacts" / item["sha256"][:2] / item["sha256"]
    assert stored.read_bytes() == PDF

    screenshot = client.post(
        url, data={"title": "Admin centre screenshot"}, files={"file": ("a.png", PNG, "image/png")}
    )
    assert screenshot.json()["docket"]["manualEvidence"][1]["kind"] == "screenshot"

    duplicate = client.post(
        url, data={"title": "Again"}, files={"file": ("p.pdf", PDF, "application/pdf")}
    )
    assert duplicate.status_code == 422 and "already attached" in duplicate.json()["detail"]
    # The claimed type is ignored: the bytes decide.
    html = client.post(
        url,
        data={"title": "Not a PDF"},
        files={"file": ("x.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
    )
    assert html.status_code == 422 and "PDF documents and PNG screenshots" in html.json()["detail"]
    assert verify_database(synced, data_dir).ok


def test_manual_evidence_limits(
    synced: Session, tenant: Tenant, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import adjudicator.dockets as dockets

    fw = get_framework(synced, "nist-csf-2")
    control = get_control(synced, fw, "GV.PO-01")
    monkeypatch.setattr(dockets, "MAX_EVIDENCE_BYTES", 16)
    with pytest.raises(DocketProblem, match="larger than"):
        add_manual_evidence(
            synced,
            tenant=tenant,
            framework=fw,
            control=control,
            title="Big",
            data=PDF,
            actor="t",
            data_dir=data_dir,
        )
    with pytest.raises(DocketProblem, match="empty"):
        add_manual_evidence(
            synced,
            tenant=tenant,
            framework=fw,
            control=control,
            title="Empty",
            data=b"",
            actor="t",
            data_dir=data_dir,
        )
    with pytest.raises(DocketProblem, match="title is required"):
        add_manual_evidence(
            synced,
            tenant=tenant,
            framework=fw,
            control=control,
            title=" ",
            data=PDF,
            actor="t",
            data_dir=data_dir,
        )


def test_tenant_resolution(synced: Session) -> None:
    with pytest.raises(NotFound, match="No tenant yet"):
        resolve_tenant(synced, None)
    with pytest.raises(NotFound, match="doesn't exist"):
        resolve_tenant(synced, uuid.uuid4())


def test_prowler_checks_join_cis_dockets_only_after_a_prowler_run(
    synced: Session, data_dir: Path
) -> None:
    """Optional sources don't make controls Partial for tenants that don't use them."""
    from adjudicator.importer import import_run

    root = Path(__file__).resolve().parents[3]
    maester = root / "fixtures" / "contract" / "maester" / "v2.1" / "TestResults-contract.json"
    prowler = (
        root
        / "fixtures"
        / "contract"
        / "prowler"
        / "v5.56"
        / "prowler-output-harbourline.ocsf.json"
    )
    first = import_run(synced, tool="maester", data=maester.read_bytes(), data_dir=data_dir)
    tenant = first.run.tenant
    framework = get_framework(synced, "cis-m365")
    control = get_control(synced, framework, "1.1.3")
    at = datetime(2027, 1, 1, tzinfo=UTC)

    before = build_dockets(synced, tenant, [control], at)[0]
    assert not any("prowler:" in r for r in before.status.reasons)

    # The Prowler file is for another fictional tenant; import it into this one by ID.
    data = prowler.read_bytes().replace(
        b"d5ffead2-0555-4abc-b5f0-734ccd124d13", (tenant.tenant_guid or "").encode()
    )
    data = data.replace(b"harbourline.example", (tenant.primary_domain or "x.example").encode())
    import_run(synced, tool="prowler", data=data, data_dir=data_dir, tenant_id=tenant.id)
    after = build_dockets(synced, tenant, [control], at)[0]
    assert after.status.status == "failing"
    assert any(
        "admincenter_users_between_two_and_four_global_admins" in r for r in after.status.reasons
    )
