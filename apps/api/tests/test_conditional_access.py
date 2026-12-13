"""Conditional Access snapshots (v5 M1): collection, rendering, diffs, storage, API, checks."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import ca_store, demo
from adjudicator.ca_collect import (
    NAMED_LOCATIONS,
    POLICIES,
    CaPermissionError,
    collect,
    fixed_clock,
)
from adjudicator.conditional_access import check_record, diff, normalise, render
from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import replay_transport

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "fixtures" / "harbourline-ca"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"


def raw(day: str) -> dict[str, Any]:
    return json.loads((FIXTURE / f"ca-day-{day}.json").read_text(encoding="utf-8"))


def resolve(kind: str, value: str) -> str:
    names = {
        "65e471e0-d6c9-4003-ac43-16dfc8663eb4": "Break-glass accounts",
        "ce5c962a-86d4-5f3b-8d6e-ebcd98886f92": "Finance",
        "62e90394-69f5-4237-9190-012177145e10": "Global Administrator",
        "e8611ab8-c189-46e8-94e1-60213ab1f814": "Privileged Role Administrator",
        "194ae4cb-b126-40b2-bd5b-6091b380977d": "Security Administrator",
    }
    if kind == "location":
        return "Canada (fictional location)"
    return f"{kind} {names.get(value, value[:8])}"


def policies(day: str) -> dict[str, dict[str, Any]]:
    return {p["displayName"]: normalise(p, resolve) for p in raw(day)["policies"]}


# Golden renderings of every policy in the fixture: each documented condition and grant
# type the fixture uses appears at least once (ADR 0035).
GOLDEN = {
    "Require MFA for all users": "Requires multifactor authentication for all users except group "
    "Break-glass accounts, for all cloud apps.",
    "Block legacy authentication": "Blocks access for all users except group Break-glass "
    "accounts, for all cloud apps, from Exchange ActiveSync or other (legacy) clients.",
    "Phishing-resistant MFA for administrators": "Requires the Phishing-resistant MFA "
    "authentication strength for role Global Administrator, role Privileged Role Administrator "
    "and role Security Administrator except user 518f47a5 and user 895a456c, for all cloud apps; "
    "session: sign-in again every 8 hours.",
    "Block sign-ins from outside Canada": "Blocks access for all users except group Break-glass "
    "accounts, for all cloud apps, except from Canada (fictional location).",
    "Compliant or hybrid-joined device for Finance": "Requires a compliant device or a "
    "hybrid-joined device for group Finance, for Office 365, on Windows or macOS.",
    "MFA for risky sign-ins": "Requires multifactor authentication for all users except group "
    "Break-glass accounts, for all cloud apps, when sign-in risk is high or medium; session: "
    "sign-in again every time.",
}


def test_golden_renderings() -> None:
    rendered = {name: render(p) for name, p in policies("030").items()}
    assert rendered == GOLDEN


def test_rendering_of_other_documented_values() -> None:
    policy = normalise(
        {
            "id": "x",
            "displayName": "Odd one",
            "state": "enabledForReportingButNotEnforced",
            "conditions": {
                "users": {"includeUsers": ["GuestsOrExternalUsers"], "excludeRoles": ["r1"]},
                "applications": {"includeUserActions": ["urn:user:registersecurityinfo"]},
                "clientAppTypes": ["browser", "mobileAppsAndDesktopClients"],
                "platforms": {"includePlatforms": ["all"], "excludePlatforms": ["linux"]},
                "locations": {"includeLocations": ["AllTrusted"]},
                "userRiskLevels": ["high"],
            },
            "grantControls": {
                "operator": "AND",
                "builtInControls": ["mfa", "passwordChange"],
                "termsOfUse": ["t1"],
            },
            "sessionControls": {
                "persistentBrowser": {"mode": "never", "isEnabled": True},
                "applicationEnforcedRestrictions": {"isEnabled": True},
                "cloudAppSecurity": {"cloudAppSecurityType": "monitorOnly", "isEnabled": True},
                "signInFrequency": {"value": 1, "type": "days", "isEnabled": True},
            },
        },
        resolve,
    )
    assert render(policy) == (
        "Requires multifactor authentication, a password change and accepting the terms of use "
        "for guests and external users except role r1, when registering security info, from "
        "browsers or mobile and desktop apps, not on Linux, from all trusted locations, when user "
        "risk is high; session: sign-in again every 1 day, persistent browser never, app-enforced "
        "restrictions and Defender for Cloud Apps (monitorOnly)."
    )


def test_a_value_microsoft_adds_later_is_shown_not_dropped() -> None:
    p = normalise(
        {"id": "x", "state": "enabled", "grantControls": {"builtInControls": ["newControl"]}},
        resolve,
    )
    assert "newControl" in render(p)


def test_the_story_diff_is_exact() -> None:
    def changes(a: str, b: str) -> list[tuple[str, str, list[str]]]:
        before = [normalise(p, resolve) for p in raw(a)["policies"]]
        after = [normalise(p, resolve) for p in raw(b)["policies"]]
        return [(c["kind"], c["name"], c["lines"]) for c in diff(before, after)]

    assert changes("030", "031") == [("changed", "Require MFA for all users", ["On → Off"])]
    assert changes("031", "034") == [("changed", "Require MFA for all users", ["Off → On"])]
    assert changes("030", "034") == []


def test_diff_lines_for_added_removed_and_changed_fields() -> None:
    base = policies("030")["Require MFA for all users"]
    changed = json.loads(json.dumps(base))
    changed["name"] = "MFA everyone"
    changed["users"]["exclude"].append("group Reception")
    changed["grant"]["controls"] = ["block"]
    changed["session"]["signInFrequency"] = "every 4 hours"
    extra = dict(base, id="new", name="New one")
    result = diff([base], [changed, extra])
    assert [c["kind"] for c in result] == ["added", "changed"]
    assert result[0]["lines"][0].startswith("added (On): Requires multifactor authentication")
    assert result[1]["lines"] == [
        "renamed from “Require MFA for all users”",
        "users excluded: added group Reception",
        "grant: “Requires multifactor authentication” → “Blocks access”",
        "sign-in frequency: off → every 4 hours",
    ]
    assert diff([base], [])[0]["lines"] == ["removed (was On)"]


def test_check_records() -> None:
    p = policies("031")
    mfa = check_record(p["Require MFA for all users"])
    assert mfa["enabled"] is False and mfa["requires_mfa"] and mfa["all_users"] and mfa["all_apps"]
    legacy = check_record(p["Block legacy authentication"])
    assert legacy["blocks"] and legacy["legacy_clients"]
    assert check_record(p["MFA for risky sign-ins"])["risk_based"] is True
    assert check_record(p["Block sign-ins from outside Canada"])["report_only"] is True


# ---------------------------------------------------------------- collection


def recording(status: int = 200) -> dict[str, Any]:
    day = raw("030")
    return {
        "responses": {
            "/v1.0" + POLICIES: {
                "status": status,
                "body": {"value": day["policies"]}
                if status == 200
                else {"error": {"code": "Authorization_RequestDenied"}},
            },
            "/v1.0" + NAMED_LOCATIONS: {"status": 200, "body": {"value": day["namedLocations"]}},
        }
    }


def test_collect_is_read_only_and_names_the_permission() -> None:
    at = datetime(2026, 9, 30, 5, 30, tzinfo=UTC)
    with GraphClient(
        lambda: "x", transport=replay_transport(recording()), sleep=lambda _s: None
    ) as client:
        collected = collect(client, tenant_guid=TENANT, clock=fixed_clock(at))
    assert len(collected["policies"]) == 6 and len(collected["namedLocations"]) == 2
    assert collected["takenAt"] == "2026-09-30T05:30:00Z"
    with (
        GraphClient(
            lambda: "x", transport=replay_transport(recording(403)), sleep=lambda _s: None
        ) as client,
        pytest.raises(CaPermissionError, match=r"Policy\.Read\.All"),
    ):
        collect(client, tenant_guid=TENANT)


# ------------------------------------------------------------ store and API


def _demo(engine: Engine, data_dir: Path) -> tuple[Session, Any]:
    from adjudicator.models import Tenant

    session = Session(engine)
    demo.seed_identity(session, data_dir)
    demo.seed_ca(session, data_dir)
    return session, session.query(Tenant).filter_by(is_demo=True).one()


def test_store_redacts_dedupes_and_ledgers(engine: Engine, data_dir: Path) -> None:
    from adjudicator.models import CaSnapshot, LedgerEntry

    session, tenant = _demo(engine, data_dir)
    stored = session.scalars(select(CaSnapshot)).all()
    assert len(stored) == 3
    _snap, created = ca_store.store(
        session,
        tenant=tenant,
        raw=raw("034") | {"takenAt": "2026-10-05T05:30:00Z"},
        data_dir=data_dir,
        actor="t",
    )
    assert created is False  # nothing changed but the time
    entries = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == "ca.snapshot")
    ).all()
    assert [e.payload["changes"] for e in entries] == [0, 1, 1]
    document = json.dumps(ca_store.content(session, data_dir, stored[-1]))
    for real_id in ("895a456c-ad7f-4846-b9ed-461e8184ca63", "65e471e0-d6c9-4003-ac43-16dfc8663eb4"):
        assert real_id not in document
    assert "breakglass" not in document and "Break-glass accounts" in document


def test_api_shows_policies_and_changes(client: object, engine: Engine, data_dir: Path) -> None:
    from fastapi.testclient import TestClient

    assert isinstance(client, TestClient)
    _demo(engine, data_dir)
    body = client.get("/api/ca").json()
    assert len(body["snapshots"]) == 3 and len(body["policies"]) == 6
    mfa = next(p for p in body["policies"] if p["name"] == "Require MFA for all users")
    assert mfa["stateLabel"] == "On"
    assert [(c["policy"], c["lines"]) for c in body["changes"]] == [
        ("Require MFA for all users", ["Off → On"]),
        ("Require MFA for all users", ["On → Off"]),
    ]
    oct1 = body["snapshots"][1]["id"]
    older = client.get("/api/ca", params={"snapshotId": oct1}).json()
    assert (
        next(p for p in older["policies"] if p["name"] == "Require MFA for all users")["stateLabel"]
        == "Off"
    )
    assert (
        client.get(
            "/api/ca", params={"snapshotId": "00000000-0000-0000-0000-000000000000"}
        ).status_code
        == 404
    )


def test_cli_import_and_show(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main

    session, _tenant = _demo(engine, data_dir)
    later = data_dir / "ca-later.json"
    changed = raw("034")
    changed["takenAt"] = "2026-10-20T05:30:00Z"
    changed["policies"][3]["state"] = "enabled"  # outside-Canada block goes from report-only to on
    later.write_text(json.dumps(changed), encoding="utf-8")
    assert main(["ca", "import", str(later), "--tenant", "harbourline.example"]) == 0
    out = capsys.readouterr().out
    assert "Block sign-ins from outside Canada: Report-only → On" in out
    assert main(["ca", "show", "--tenant", "harbourline.example"]) == 0
    assert "[On] Block sign-ins from outside Canada" in capsys.readouterr().out
    other = dict(changed, tenantId="11111111-2222-3333-4444-555555555555")
    later.write_text(json.dumps(other), encoding="utf-8")
    assert main(["ca", "import", str(later), "--tenant", "harbourline.example"]) == 1
    del session


def test_writ_carries_policies_and_the_changes_in_the_period(
    engine: Engine, data_dir: Path
) -> None:
    from adjudicator.catalogs import load_bundle
    from adjudicator.config import get_settings
    from adjudicator.dockets import get_framework
    from adjudicator.frameworks import sync_catalogs
    from adjudicator.writ import export_writ, parse_period
    from adjudicator.writ_verify import verify_writ

    session = Session(engine)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_identity(session, data_dir)
    demo.seed_ca(session, data_dir)
    tenant = (
        session.query(__import__("adjudicator.models", fromlist=["Tenant"]).Tenant)
        .filter_by(is_demo=True)
        .one()
    )
    exported = export_writ(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=get_framework(session, "nist-csf-2"),
        period=parse_period("2026-09-01", "2026-11-29", today=datetime(2026, 11, 30).date()),
        include_raw=False,
        actor="tests",
        now=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(exported.data)) as archive:
        ca = json.loads(archive.read("configuration/conditional-access.json"))
        summary = archive.read("summary.html").decode("utf-8")
    assert [(c["seenAt"][:10], c["lines"]) for c in ca["changes"]] == [
        ("2026-10-01", ["On → Off"]),
        ("2026-10-04", ["Off → On"]),
    ]
    assert 'id="conditional-access"' in summary and "On → Off" in summary
    path = data_dir / "w.zip"
    path.write_bytes(exported.data)
    assert verify_writ(path).ok
