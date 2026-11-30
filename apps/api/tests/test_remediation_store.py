"""Excommunication with the database: planning, verification by snapshot, the script, the API."""

from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_identity import generator, raw_snapshot

from adjudicator import cli, demo
from adjudicator.access_review import GLOBAL_ADMIN_KEY, Scope
from adjudicator.campaigns import complete, create_campaign, decide, update_settings
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.identity import raw_values
from adjudicator.identity_store import store_snapshot
from adjudicator.models import LedgerEntry, ReviewCampaign, Tenant
from adjudicator.redaction import token
from adjudicator.remediation import BLOCK_BREAK_GLASS
from adjudicator.remediation_store import (
    RemediationProblem,
    generate_script,
    make_plan,
    remediations,
)

BUNDLE = load_bundle(get_settings().catalog_dir)
COMPLETED = datetime(2026, 10, 20, 16, tzinfo=UTC)


def _tenant(session: Session) -> Tenant:
    return session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()


def _entries(session: Session, prefix: str = "remediation.") -> list[LedgerEntry]:
    return list(
        session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.entry_type.startswith(prefix))
            .order_by(LedgerEntry.seq)
        )
    )


def _states(session: Session, campaign: ReviewCampaign) -> dict[str, str]:
    rows = remediations(session, campaign)
    return {f"{r.item.resource_name} {r.item.assignment_type}": r.state for r in rows}


def _forbidden() -> set[str]:
    values: set[str] = set()
    for day in (1, 45, 88):
        values |= raw_values(raw_snapshot(day))
    return {v for v in values if len(v) >= 6}


# -------------------------------------------------- a review completed on day 45


@pytest.fixture
def day45_review(engine: Engine, data_dir: Path) -> tuple[Session, ReviewCampaign]:
    """Snapshots for days 1 and 45 only; a review revokes the disabled Global
    Administrator and the referrals guest who leaves on day 75."""
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    tenant = demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
    for day in (1, 45):
        store_snapshot(session, tenant=tenant, raw=raw_snapshot(day), data_dir=data_dir, actor="t")
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Autumn access review",
        scope=Scope(frozenset({"privileged_roles", "guests"}), frozenset()),
        reviewers=None,
        due_at=datetime(2026, 10, 31, tzinfo=UTC),
        actor="tests",
        data_dir=data_dir,
        now=datetime(2026, 10, 15, 9, tzinfo=UTC),
    )
    ids = generator()
    former, leaving = ids.oid("user:former-it"), ids.oid("guest:ortho-4")
    revoke = [
        i.id
        for i in campaign.items
        if (i.principal_object_id == former and i.resource_key == GLOBAL_ADMIN_KEY)
        or (i.principal_object_id == leaving and i.resource_name == "Partner - referrals")
    ]
    assert len(revoke) == 2

    def say(item_ids: list[Any], decision: str, why: str | None) -> None:
        decide(
            session,
            tenant=tenant,
            campaign=campaign,
            item_ids=item_ids,
            decision=decision,
            justification=why,
            actor="IT lead",
            data_dir=data_dir,
            now=datetime(2026, 10, 16, 10, tzinfo=UTC),
        )

    say(revoke, "revoke", "Not needed any more.")
    say([i.id for i in campaign.items if i.decision is None and i.privileged], "keep", "Needed.")
    say([i.id for i in campaign.items if i.decision is None], "keep", None)
    complete(
        session, tenant=tenant, campaign=campaign, actor="tests", data_dir=data_dir, now=COMPLETED
    )
    return session, campaign


def test_completing_a_review_plans_each_revocation(
    day45_review: tuple[Session, ReviewCampaign],
) -> None:
    session, campaign = day45_review
    assert _states(session, campaign) == {
        "Global Administrator active": "planned",
        "Partner - referrals member": "planned",
    }
    rows = remediations(session, campaign)
    assert {r.action for r in rows} == {"remove_role_assignment", "remove_group_member"}
    [planned] = _entries(session)
    assert planned.entry_type == "remediation.planned"
    assert len(planned.payload["items"]) == 2
    assert not {v for v in _forbidden() if v in json.dumps(planned.payload)}


def test_the_day_88_snapshot_verifies_one_revocation_and_not_the_other(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    """AC: the guest left the referrals group on day 75; the Global Admin role is still there."""
    session, campaign = day45_review
    tenant = _tenant(session)
    outcome = store_snapshot(
        session, tenant=tenant, raw=raw_snapshot(88), data_dir=data_dir, actor="t"
    )
    assert _states(session, campaign) == {
        "Global Administrator active": "not_observed",
        "Partner - referrals member": "verified",
    }
    settled = [e for e in _entries(session) if e.entry_type != "remediation.planned"]
    assert sorted(e.entry_type for e in settled) == [
        "remediation.not_observed",
        "remediation.verified",
    ]
    assert {e.payload["snapshotId"] for e in settled} == {str(outcome.snapshot.id)}
    for row in remediations(session, campaign):
        assert row.checked_snapshot_id == outcome.snapshot.id

    # A later snapshot without the role settles the other one.
    later = copy.deepcopy(raw_snapshot(88))
    former = generator().oid("user:former-it")
    later["sections"]["roleAssignments"] = [
        a for a in later["sections"]["roleAssignments"] if a.get("principalId") != former
    ]
    later["takenAt"] = "2026-11-29T05:30:00Z"
    store_snapshot(session, tenant=tenant, raw=later, data_dir=data_dir, actor="t")
    assert set(_states(session, campaign).values()) == {"verified"}
    assert [e.entry_type for e in _entries(session)][-1] == "remediation.verified"


def test_a_snapshot_older_than_the_review_says_nothing(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    session, campaign = day45_review
    older = copy.deepcopy(raw_snapshot(45))
    older["takenAt"] = "2026-10-18T05:30:00Z"  # after day 45, before completion
    store_snapshot(session, tenant=_tenant(session), raw=older, data_dir=data_dir, actor="t")
    assert set(_states(session, campaign).values()) == {"planned"}


def test_plans_need_a_completed_review(engine: Engine, data_dir: Path) -> None:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    assert demo.seed_identity(session, data_dir) == 3
    tenant = _tenant(session)
    campaign = create_campaign(
        session,
        tenant=tenant,
        name="Open review",
        scope=Scope(frozenset({"privileged_roles"}), frozenset()),
        reviewers=None,
        due_at=datetime.now(UTC) + timedelta(days=7),
        actor="tests",
        data_dir=data_dir,
    )
    with pytest.raises(RemediationProblem, match="Complete it first"):
        make_plan(session, tenant=tenant, campaign=campaign, data_dir=data_dir, actor="t")


def test_break_glass_is_rechecked_every_time_a_plan_is_made(
    day45_review: tuple[Session, ReviewCampaign], data_dir: Path
) -> None:
    session, campaign = day45_review
    tenant = _tenant(session)
    former = generator().oid("user:former-it")

    def break_glass(keys: list[str]) -> None:
        update_settings(
            session,
            tenant=tenant,
            partner_domains=[],
            break_glass_keys=keys,
            global_admin_limit=4,
            actor="tests",
            data_dir=data_dir,
        )

    break_glass([token("id", former, tenant.redaction_salt)])
    text, _ = generate_script(
        session, tenant=tenant, campaign=campaign, data_dir=data_dir, actor="t"
    )
    assert _states(session, campaign)["Global Administrator active"] == "blocked"
    assert f"# NOT INCLUDED. {BLOCK_BREAK_GLASS}" in text
    assert text.count("Invoke-Revocation -Number") == 1
    replanned = _entries(session, "remediation.planned")[-1]
    assert replanned.payload["items"][0]["blockedReason"] == BLOCK_BREAK_GLASS

    break_glass([])
    text, _ = generate_script(
        session, tenant=tenant, campaign=campaign, data_dir=data_dir, actor="t"
    )
    assert _states(session, campaign)["Global Administrator active"] == "planned"
    assert text.count("Invoke-Revocation -Number") == 2


# -------------------------------------------------------------- the demo


@pytest.fixture
def reviewed(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    assert demo.seed_identity(session, data_dir) == 3
    assert demo.seed_access_review(session, data_dir) == 1
    return session


def test_the_demo_shows_one_verified_and_seven_not_observed(reviewed: Session) -> None:
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    rows = remediations(reviewed, campaign)
    assert Counter(r.state for r in rows) == {"not_observed": 7, "verified": 1}
    [verified] = [r for r in rows if r.state == "verified"]
    assert verified.item.resource_name == "Partner - referrals"
    assert Counter(e.entry_type for e in _entries(reviewed)) == {
        "remediation.planned": 1,
        "remediation.verified": 1,
        "remediation.not_observed": 7,
    }


def test_the_remediation_view_has_labels_and_no_raw_ids(
    client: TestClient, reviewed: Session
) -> None:
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    response = client.get(f"/api/access/campaigns/{campaign.id}/remediation")
    assert response.status_code == 200
    body = response.json()
    assert body["counts"]["verified"] == 1 and body["counts"]["notObserved"] == 7
    assert body["open"] == 7 and body["directExecutionEnabled"] is False
    labels = {i["stateLabel"] for i in body["items"]}
    assert labels == {"Revoked (verified)", "Revocation not observed"}
    assert all(i["checkedAt"] for i in body["items"])
    text = response.text + client.get("/api/ledger?limit=500").text
    assert sorted(v for v in _forbidden() if v in text) == []


def test_the_script_download_is_an_explicit_ledgered_opt_in(
    client: TestClient, reviewed: Session
) -> None:
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    url = f"/api/access/campaigns/{campaign.id}/remediation/script"
    refused = client.post(url, json={})
    assert refused.status_code == 422
    assert "real object IDs" in refused.json()["detail"]
    response = client.post(url, json={"includeRawIds": True})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        'attachment; filename="excommunication-autumn-access-review.ps1"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.content.startswith(b"\xef\xbb\xbf")
    text = response.content.decode("utf-8-sig")
    assert text.count("Invoke-Revocation -Number") == 7
    assert "# NOT INCLUDED. Already verified as revoked." in text
    [entry] = _entries(reviewed, "remediation.script_generated")
    assert entry.payload["scriptSha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert (entry.payload["inScript"], entry.payload["notIncluded"]) == (7, 1)


def test_writes_need_the_client_header(client: TestClient, reviewed: Session) -> None:
    campaign = reviewed.scalars(select(ReviewCampaign)).one()
    response = client.post(
        f"/api/access/campaigns/{campaign.id}/remediation/script",
        json={"includeRawIds": True},
        headers={"X-Adjudicator-Client": ""},
    )
    assert response.status_code in (400, 403, 422)
    assert _entries(reviewed, "remediation.script_generated") == []


# ------------------------------------------------------------------- CLI


def test_cli_plan_and_script(
    reviewed: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["remediate", "plan", "Autumn access review"]) == 0
    out = capsys.readouterr().out
    assert "[1] Remove the role assignment: " in out
    assert "Not included: " in out and "Already verified as revoked." in out
    target = tmp_path / "x.ps1"
    assert cli.main(["remediate", "script", "Autumn access review", "--out", str(target)]) == 0
    assert target.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "keep it private" in capsys.readouterr().out


def test_cli_direct_execution_is_off_by_default(
    reviewed: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["remediate", "dry-run", "Autumn access review", "--device-code"])
    assert code == 2
    assert "Direct execution is off" in capsys.readouterr().err
    code = cli.main(
        ["remediate", "execute", "Autumn access review", "--confirm-domain", "harbourline.example"]
    )
    assert code == 2
