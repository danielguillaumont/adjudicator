"""Import service, upload API, CLI and demo seed (BUILD_PLAN.md Phase 2)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from adjudicator import cli, demo
from adjudicator.importer import ImportRefused, import_run
from adjudicator.models import Artifact, Check, CheckResult, CollectionRun, Tenant
from adjudicator.parsers import ParseError

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures"
STORY_DIR = FIXTURES / "harbourline"
STORY = json.loads((STORY_DIR / "story.json").read_text(encoding="utf-8"))
MAESTER_21 = FIXTURES / "contract" / "maester" / "v2.1" / "TestResults-contract.json"
MAESTER_1X = FIXTURES / "contract" / "maester" / "v1.x" / "TestResults-contract.json"
SCUBA_SAMPLE = FIXTURES / "contract" / "scubagear" / "v2.0.0" / "ScubaResults_sample.json"
PROWLER = FIXTURES / "contract" / "prowler" / "v5.56" / "prowler-output-harbourline.ocsf.json"

EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PUBLIC_ADDRESSES = {"reports@dmarc.cyber.dhs.gov"}
IPV4 = re.compile(r"\b(?:192\.0\.2|198\.51\.100|203\.0\.113)\.\d{1,3}\b")


def _story_path(tool: str, day: int) -> Path:
    entry = next(f for f in STORY["files"] if f["tool"] == tool and f["day"] == day)
    return STORY_DIR / entry["path"]


def _upload(client: TestClient, tool: str, path: Path, **extra: str) -> Any:
    return client.post(
        "/api/runs",
        data={"tool": tool, **extra},
        files={"file": (path.name, path.read_bytes(), "application/json")},
    )


@pytest.fixture
def session(engine: Engine) -> Session:
    return Session(engine, expire_on_commit=False)


# -------------------------------------------------------------- import service


def test_import_creates_tenant_run_results_and_artifact(session: Session, data_dir: Path) -> None:
    data = _story_path("maester", 31).read_bytes()
    outcome = import_run(session, tool="maester", data=data, data_dir=data_dir)
    assert outcome.created and outcome.tenant_created
    tenant = session.scalars(select(Tenant)).one()
    assert (tenant.display_name, tenant.tenant_guid) == (
        "Harbourline Dental Group (fictional)",
        STORY["tenant"]["tenant_guid"],
    )
    assert tenant.primary_domain == "harbourline.example"
    run = outcome.run
    assert (run.tool, run.parser_version) == ("maester", "maester-2")
    digest = hashlib.sha256(data).hexdigest()
    assert run.artifact_sha256 == digest
    artifact = session.get(Artifact, digest)
    assert artifact and (data_dir / artifact.storage_path).read_bytes() == data
    result = session.scalar(select(CheckResult).where(CheckResult.check_ref == "maester:MT.1007"))
    assert result and result.outcome == "fail"
    assert session.get(Check, "maester:MT.1007").title.startswith("At least one Conditional Access")  # type: ignore[union-attr]
    assert "Imported the Maester run from 2026-10-01" in outcome.message


def test_prowler_import_rolls_up_and_redacts(session: Session, data_dir: Path) -> None:
    outcome = import_run(session, tool="prowler", data=PROWLER.read_bytes(), data_dir=data_dir)
    assert outcome.created and outcome.tenant_created
    run = outcome.run
    assert (run.tool, run.parser_version, run.tool_version) == (
        "prowler",
        "prowler-ocsf-1",
        "5.56.0",
    )
    tenant = session.scalars(select(Tenant)).one()
    assert tenant.tenant_guid == STORY["tenant"]["tenant_guid"]
    groups = session.scalar(
        select(CheckResult).where(
            CheckResult.check_ref == "prowler:admincenter_groups_not_public_visibility"
        )
    )
    assert groups is not None and groups.outcome == "fail"
    assert "ops-lead@" not in groups.details_redacted
    assert re.search(r"user-[0-9a-f]{12}", groups.details_redacted)
    muted = session.scalar(
        select(CheckResult).where(
            CheckResult.check_ref == "prowler:admincenter_external_calendar_sharing_disabled"
        )
    )
    assert muted is not None
    assert (muted.outcome, muted.original_outcome, muted.override) == ("skipped", "fail", "omitted")
    check = session.get(Check, "prowler:entra_admin_users_cloud_only")
    assert check is not None and check.tool == "prowler"
    assert "Imported the Prowler run" in outcome.message


def test_same_file_twice_is_idempotent(session: Session, data_dir: Path) -> None:
    data = _story_path("scubagear", 5).read_bytes()
    first = import_run(session, tool="scubagear", data=data, data_dir=data_dir)
    second = import_run(session, tool="scubagear", data=data, data_dir=data_dir)
    assert first.created and not second.created
    assert second.run.id == first.run.id
    assert second.message.startswith("Already imported") and "Nothing changed" in second.message
    assert session.scalar(select(func.count()).select_from(CollectionRun)) == 1
    assert session.scalar(select(func.count()).select_from(Artifact)) == 1


def test_owner_override_is_stored_with_the_original(session: Session, data_dir: Path) -> None:
    import_run(
        session, tool="scubagear", data=_story_path("scubagear", 5).read_bytes(), data_dir=data_dir
    )
    omitted = session.scalar(
        select(CheckResult).where(CheckResult.check_ref == "scuba:MS.TEAMS.5.1v2")
    )
    assert omitted is not None
    assert (omitted.outcome, omitted.original_outcome, omitted.override) == (
        "skipped",
        "warn",
        "omitted",
    )
    assert omitted.override_note_redacted == "Teams apps are managed by the MSP (fictional)."


def test_details_are_redacted_before_storage(session: Session, data_dir: Path) -> None:
    import_run(
        session, tool="maester", data=_story_path("maester", 52).read_bytes(), data_dir=data_dir
    )
    result = session.scalar(select(CheckResult).where(CheckResult.check_ref == "maester:MT.1033"))
    assert result is not None
    assert "breakglass" not in result.details_redacted
    assert re.search(r"user-[0-9a-f]{12}", result.details_redacted)
    assert re.search(r"id-[0-9a-f]{12}", result.details_redacted)


def test_wrong_tenant_is_refused(session: Session, data_dir: Path) -> None:
    other = Tenant(
        display_name="Other practice (fictional)",
        tenant_guid="0b7e3f21-6c4d-4a8e-b9f0-2d1c5e7a9b34",
        primary_domain="other.example",
    )
    session.add(other)
    session.commit()
    with pytest.raises(ImportRefused, match=r"but Other practice .* is 0b7e3f21"):
        import_run(
            session,
            tool="maester",
            data=MAESTER_21.read_bytes(),
            data_dir=data_dir,
            tenant_id=other.id,
        )


def test_file_without_tenant_needs_a_choice_when_several_exist(
    session: Session, data_dir: Path
) -> None:
    doc = json.loads(MAESTER_21.read_text(encoding="utf-8"))
    doc.pop("TenantId")
    session.add_all(
        [
            Tenant(display_name="A (fictional)", primary_domain="a.example"),
            Tenant(display_name="B (fictional)", primary_domain="b.example"),
        ]
    )
    session.commit()
    with pytest.raises(ImportRefused, match="Choose the tenant"):
        import_run(session, tool="maester", data=json.dumps(doc).encode(), data_dir=data_dir)


def test_wrong_tool_is_refused(session: Session, data_dir: Path) -> None:
    with pytest.raises(ParseError, match="This is ScubaGear output"):
        import_run(session, tool="maester", data=SCUBA_SAMPLE.read_bytes(), data_dir=data_dir)
    assert session.scalar(select(func.count()).select_from(CollectionRun)) == 0
    assert not (data_dir / "artifacts").exists()


@pytest.mark.skipif(not hasattr(__import__("os"), "geteuid"), reason="POSIX file modes only")
def test_artifacts_are_owner_only(session: Session, data_dir: Path) -> None:
    outcome = import_run(session, tool="maester", data=MAESTER_21.read_bytes(), data_dir=data_dir)
    path = data_dir / f"artifacts/{outcome.run.artifact_sha256[:2]}/{outcome.run.artifact_sha256}"
    assert path.stat().st_mode & 0o777 == 0o600


# ------------------------------------------------------------------------ API


def test_upload_then_duplicate(client: TestClient) -> None:
    first = _upload(client, "maester", MAESTER_21)
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["created"] is True and body["tenantCreated"] is True
    assert body["run"]["resultCount"] == 6
    assert body["run"]["outcomeCounts"] == {
        "pass": 1,
        "fail": 1,
        "skipped": 2,
        "error": 1,
        "manual": 1,
    }
    again = _upload(client, "maester", MAESTER_21)
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert again.json()["run"]["id"] == body["run"]["id"]
    assert again.json()["message"].startswith("Already imported")


def test_upload_wrong_tool_gives_a_specific_error(client: TestClient) -> None:
    response = _upload(client, "scubagear", MAESTER_21)
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "This is Maester output, not ScubaGear. Choose Maester and upload it again."
    )


def test_upload_too_large(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from adjudicator.routes import runs

    monkeypatch.setattr(runs, "MAX_UPLOAD_BYTES", 100)
    response = _upload(client, "maester", MAESTER_21)
    assert response.status_code == 413
    assert "larger than" in response.json()["detail"]


def test_upload_unknown_tool_and_tenant(client: TestClient) -> None:
    assert _upload(client, "nessus", MAESTER_21).status_code == 422
    missing = _upload(
        client, "maester", MAESTER_21, tenantId="5d1e0c2b-3f4a-4b6c-8d7e-9f0a1b2c3d4e"
    )
    assert missing.status_code == 409
    assert "doesn't exist" in missing.json()["detail"]


def test_writes_need_the_client_header(client: TestClient) -> None:
    response = client.post(
        "/api/runs",
        data={"tool": "maester"},
        files={"file": ("a.json", MAESTER_21.read_bytes(), "application/json")},
        headers={"X-Adjudicator-Client": ""},
    )
    assert response.status_code == 403
    assert "X-Adjudicator-Client" in response.json()["detail"]


def test_unknown_host_is_refused(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Host": "attacker.example"})
    assert response.status_code == 400


def test_list_and_detail(client: TestClient) -> None:
    _upload(client, "scubagear", _story_path("scubagear", 5))
    _upload(client, "maester", _story_path("maester", 2))
    tenants = client.get("/api/tenants").json()
    assert [t["displayName"] for t in tenants] == ["Harbourline Dental Group (fictional)"]
    assert "redactionSalt" not in tenants[0]
    runs = client.get("/api/runs").json()
    assert [r["tool"] for r in runs] == ["scubagear", "maester"]  # newest first
    only_scuba = client.get("/api/runs", params={"tool": "scubagear"}).json()
    assert len(only_scuba) == 1
    detail = client.get(f"/api/runs/{only_scuba[0]['id']}").json()
    rows = {r["checkRef"]: r for r in detail["results"]}
    assert rows["scuba:MS.TEAMS.5.1v2"]["override"] == "omitted"
    assert rows["scuba:MS.TEAMS.5.1v2"]["originalOutcome"] == "warn"
    assert rows["scuba:MS.AAD.3.2v2"]["title"] == "MFA SHALL be enforced for all users."
    assert client.get("/api/runs/5d1e0c2b-3f4a-4b6c-8d7e-9f0a1b2c3d4e").status_code == 404


def _fixture_identities() -> set[str]:
    found: set[str] = set()
    for path in FIXTURES.rglob("*.json"):
        text = path.read_text(encoding="utf-8-sig")
        found.update(EMAIL.findall(text))
        found.update(IPV4.findall(text))
    # CISA's public DMARC reporting address is part of the CC0 requirement text
    # (MS.EXO.4.3v1), not a tenant identity, so it may appear in check titles.
    return found - PUBLIC_ADDRESSES


def test_no_upn_email_or_ip_from_fixtures_in_any_api_response(
    client: TestClient, engine: Engine, data_dir: Path
) -> None:
    with Session(engine) as session:
        demo.seed(session, data_dir, STORY_DIR)
    # The contract fixtures belong to other fictional tenants; let the API detect them.
    for path, tool in (
        (MAESTER_21, "maester"),
        (MAESTER_1X, "maester"),
        (SCUBA_SAMPLE, "scubagear"),
        (PROWLER, "prowler"),
    ):
        response = _upload(client, tool, path)
        assert response.status_code == 201, response.text
    identities = _fixture_identities()
    assert any("breakglass" in i for i in identities) and any(
        i.startswith("203.0.113") for i in identities
    )
    bodies = [client.get("/api/health").text, client.get("/api/tenants").text]
    runs = client.get("/api/runs", params={"limit": 500}).json()
    assert len(runs) == len(STORY["files"]) + 4
    bodies.append(json.dumps(runs))
    bodies.extend(client.get(f"/api/runs/{run['id']}").text for run in runs)
    for body in bodies:
        leaked = {i for i in identities if i in body}
        assert not leaked, f"identities leaked: {sorted(leaked)[:3]}"
        assert "storagePath" not in body and "artifacts/" not in body


# ------------------------------------------------------------------- CLI, demo


def test_cli_imports_a_folder_and_reports_duplicates(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = STORY_DIR / "scubagear"
    assert cli.main(["import", "scubagear", str(folder)]) == 0
    out = capsys.readouterr().out
    assert out.count("imported ") == 12
    assert cli.main(["import", "scubagear", str(folder / "2026-09-05")]) == 0
    assert "present " in capsys.readouterr().out


def test_cli_refuses_the_wrong_tool(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["import", "scubagear", str(MAESTER_21)]) == 1
    assert "This is Maester output" in capsys.readouterr().err
    assert cli.main(["import", "maester", str(data_dir / "missing")]) == 2
    assert cli.main(["import", "maester", str(MAESTER_21), "--tenant", "nope"]) == 2


def test_demo_seed_dry_run_writes_nothing(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["demo", "seed"]) == 0
    assert "Would import Harbourline Dental Group (fictional): 85 Maester and 12 ScubaGear" in (
        capsys.readouterr().out
    )
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Tenant)) == 0


def test_demo_seed_apply_is_idempotent(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["demo", "seed", "--apply"]) == 0
    assert "97 runs imported, 0 already present" in capsys.readouterr().out
    assert cli.main(["demo", "seed", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "0 runs imported, 97 already present" in out
    assert "Larchmont Legal LLP (fictional): 0 runs imported, 11 already present" in out
    assert "Ostrander Precision Manufacturing (fictional): 0 runs imported, 61 already" in out
    with Session(engine) as session:
        tenants = list(session.scalars(select(Tenant).order_by(Tenant.display_name)))
        names = [t.display_name.split()[0] for t in tenants]
        assert names == ["Harbourline", "Larchmont", "Ostrander"]
        assert all(t.is_demo for t in tenants)


MAESTER_MERGED = FIXTURES / "contract" / "maester" / "v2.1" / "MultiTenantReport-contract.json"


def test_multi_tenant_report_imports_one_run_per_tenant(session: Session, data_dir: Path) -> None:
    from adjudicator.importer import import_runs

    data = MAESTER_MERGED.read_bytes()
    outcomes = import_runs(session, tool="maester", data=data, data_dir=data_dir)
    assert [o.created for o in outcomes] == [True, True]
    assert {o.run.tenant.display_name for o in outcomes} == {
        "Harbourline Dental Group (fictional)",
        "Larchmont Legal LLP (fictional)",
    }
    # The file is stored once and both runs point at it.
    assert session.scalar(select(func.count()).select_from(Artifact)) == 1
    assert {o.run.artifact_sha256 for o in outcomes} == {hashlib.sha256(data).hexdigest()}
    again = import_runs(session, tool="maester", data=data, data_dir=data_dir)
    assert [o.created for o in again] == [False, False]
    with pytest.raises(ImportRefused, match="runs for 2 tenants"):
        import_run(session, tool="maester", data=data, data_dir=data_dir)


def test_multi_tenant_report_into_one_tenant_takes_only_its_run(
    session: Session, data_dir: Path
) -> None:
    from adjudicator.importer import import_runs

    data = MAESTER_MERGED.read_bytes()
    larchmont = Tenant(
        display_name="Larchmont Legal LLP (fictional)",
        tenant_guid="3c9e1f47-8b2d-4e6a-9f05-7d1a2b4c6e80",
        primary_domain="larchmont.example",
    )
    other = Tenant(display_name="Someone else (fictional)", primary_domain="else.example")
    other.tenant_guid = "11111111-2222-4333-8444-555555555555"
    session.add_all([larchmont, other])
    session.commit()
    (outcome,) = import_runs(
        session, tool="maester", data=data, data_dir=data_dir, tenant_id=larchmont.id
    )
    assert outcome.created and outcome.run.tenant_id == larchmont.id
    assert "1 other tenant in the report were skipped" in outcome.message
    assert session.scalar(select(func.count()).select_from(Tenant)) == 2
    with pytest.raises(ImportRefused, match="none is Someone else"):
        import_runs(session, tool="maester", data=data, data_dir=data_dir, tenant_id=other.id)


def test_multi_tenant_upload_reports_every_run(client: TestClient) -> None:
    response = _upload(client, "maester", MAESTER_MERGED)
    assert response.status_code == 201, response.text
    body = response.json()
    assert len(body["runs"]) == 2
    assert body["message"] == "Multi-tenant report: 2 of 2 tenant runs imported."
    again = _upload(client, "maester", MAESTER_MERGED)
    assert again.status_code == 200
    assert "the rest were already present" in again.json()["message"]
