"""Identity snapshots: normalisation, the fixture story, diff, storage, API and redaction."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from adjudicator import demo
from adjudicator.config import get_settings
from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import load_recording, replay_transport
from adjudicator.identity import (
    GLOBAL_ADMIN_TEMPLATE,
    SIGN_IN_NONE_RECORDED,
    Normalised,
    RawSnapshotProblem,
    diff,
    grant_fingerprint,
    normalise,
    raw_values,
)
from adjudicator.identity_collect import collect, fixed_clock
from adjudicator.identity_store import SnapshotRefused, load_raw, store_snapshot, whois
from adjudicator.models import IdentitySnapshot, LedgerEntry, Tenant

ROOT = Path(__file__).resolve().parents[3]
IDENTITY = ROOT / "fixtures" / "harbourline-identity"
SALT = "test-salt"


def generator() -> ModuleType:
    name = "fixture_generate_identity"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts/fixtures/generate_identity.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def raw_snapshot(day: int) -> dict[str, Any]:
    recording = load_recording(IDENTITY / f"snapshot-day-{day:03d}.json")
    taken = datetime.fromisoformat(recording["takenAt"].replace("Z", "+00:00"))
    with GraphClient(lambda: "t", transport=replay_transport(recording)) as client:
        return collect(client, tenant_guid=recording["tenantId"], clock=fixed_clock(taken))


@pytest.fixture(scope="module")
def raws() -> dict[int, dict[str, Any]]:
    return {day: raw_snapshot(day) for day in (1, 45, 88)}


def person(n: Normalised, key: str) -> Any:
    object_id = generator().oid(f"user:{key}")
    return next(p for p in n.principals if p.object_id == object_id)


def global_admins(n: Normalised) -> list[Any]:
    ids = {
        g.principal_object_id
        for g in n.grants
        if g.resource_key == f"role:{GLOBAL_ADMIN_TEMPLATE}" and g.assignment_type == "active"
    }
    return [p for p in n.principals if p.object_id in ids]


# ------------------------------------------------------------ the story


def test_fixtures_are_deterministic(tmp_path: Path) -> None:
    gen = generator()
    gen.generate(tmp_path / "fresh")
    for path in sorted(IDENTITY.iterdir()):
        fresh = (tmp_path / "fresh" / path.name).read_bytes()
        assert fresh == path.read_bytes(), (
            "Regenerate: python scripts/fixtures/generate_identity.py"
        )


def test_fixture_guids_are_fixture_only(raws: dict[int, dict[str, Any]]) -> None:
    """Every object ID is a UUIDv5 in the fixture namespace (or a shared fixture ID)."""
    story = json.loads((ROOT / "fixtures/harbourline/story.json").read_text(encoding="utf-8"))
    n = normalise(raws[88], SALT)
    for p in n.principals:
        version = uuid.UUID(p.object_id).version
        assert version in (4, 5), p.object_id  # v4 ones come from the seeded main story
    assert raws[88]["tenantId"] == story["tenant"]["tenant_guid"]


def test_story_counts(raws: dict[int, dict[str, Any]]) -> None:
    counts = {day: normalise(raw, SALT).counts() for day, raw in raws.items()}
    assert counts[1]["members"] == 55 and counts[88]["members"] == 57
    assert counts[1]["guests"] == 19 and counts[45]["guests"] == 20 and counts[88]["guests"] == 20
    assert {c["groups"] for c in counts.values()} == {25}
    assert [counts[d]["globalAdmins"] for d in (1, 45, 88)] == [6, 6, 7]


def test_global_admins_include_a_disabled_account_and_a_break_glass_account(
    raws: dict[int, dict[str, Any]],
) -> None:
    n = normalise(raws[1], SALT)
    admins = global_admins(n)
    assert len(admins) == 6
    assert [p.enabled for p in admins].count(False) == 1
    assert person(n, "former-it") in admins and person(n, "former-it").enabled is False
    story = json.loads((IDENTITY / "story.json").read_text(encoding="utf-8"))
    breakglass = [p for p in admins if p.upn_redacted in {tok(u) for u in story["breakGlass"]}]
    assert len(breakglass) == 1


def tok(upn: str) -> str:
    from adjudicator.redaction import token

    return token("user", upn, SALT)


def test_apps(raws: dict[int, dict[str, Any]]) -> None:
    n = normalise(raws[88], SALT)
    apps = [
        p for p in n.principals if p.kind == "service_principal" and p.attributes["registeredHere"]
    ]
    assert len(apps) == 12
    privileged_keys = {r.resource_key for r in n.resources if r.privileged and r.kind == "app_role"}
    high = {g.principal_object_id for g in n.grants if g.resource_key in privileged_keys}
    high_apps = [a for a in apps if a.object_id in high]
    assert sorted(a.display_name_redacted for a in high_apps) == [
        "Legacy backup agent",
        "Mail automation",
    ]
    ownerless = [a for a in apps if not a.attributes["owners"]]
    assert [a.display_name_redacted for a in ownerless] == ["Legacy backup agent"]
    taken = datetime(2026, 11, 27, 5, 30, tzinfo=UTC)
    soon = [
        a.display_name_redacted
        for a in apps
        for c in a.attributes["credentials"]
        if c["endDateTime"]
        and taken <= datetime.fromisoformat(c["endDateTime"]) <= taken + timedelta(days=30)
    ]
    assert soon == ["Payroll export (fictional)"]
    payroll = next(a for a in apps if a.display_name_redacted == "Payroll export (fictional)")
    end = datetime.fromisoformat(payroll.attributes["credentials"][0]["endDateTime"])
    assert end - taken == timedelta(days=9)


def test_guests(raws: dict[int, dict[str, Any]]) -> None:
    n = normalise(raws[88], SALT)
    guests = [p for p in n.principals if p.kind == "guest"]
    story = json.loads((IDENTITY / "story.json").read_text(encoding="utf-8"))
    unmatched = [g for g in guests if g.home_domain not in story["partnerDomains"]]
    assert len(unmatched) == 1 and unmatched[0].home_domain == "oldvendor-imaging.example"
    taken = n.taken_at
    stale = [g for g in guests if g.last_sign_in and taken - g.last_sign_in > timedelta(days=90)]
    assert len(stale) == 3
    none_recorded = [g for g in guests if g.sign_in_unknown_reason == SIGN_IN_NONE_RECORDED]
    assert none_recorded == unmatched and none_recorded[0].last_sign_in is None


# -------------------------------------------------------- normalisation


def test_users_are_redacted_but_keep_their_maester_token(raws: dict[int, dict[str, Any]]) -> None:
    from adjudicator.redaction import redact

    n = normalise(raws[1], SALT)
    contractor = next(
        p for p in n.principals if p.upn_redacted == tok("it-contractor@harbourline.example")
    )
    # The same UPN in a Maester detail redacts to the same token.
    assert redact("Assigned to it-contractor@harbourline.example", SALT).endswith(
        contractor.upn_redacted
    )
    assert contractor.display_name_redacted.startswith("name-")


def test_group_and_app_names_stay_readable_but_lose_identifiers() -> None:
    raw = {
        "schema": "adjudicator.graph-identity.v1",
        "takenAt": "2026-11-01T00:00:00Z",
        "sections": {
            "groups": [{"id": "g1", "displayName": "Team of ana@harbourline.example"}],
            "servicePrincipals": [
                {
                    "id": "s1",
                    "appId": "a1",
                    "displayName": "Sync 6f1c9d4e-2b7a-4c3e-9a51-7d0e8b2f4c61",
                }
            ],
        },
    }
    n = normalise(raw, SALT)
    names = {p.object_id: p.display_name_redacted for p in n.principals}
    assert names["g1"].startswith("Team of user-")
    assert names["s1"].startswith("Sync id-")


def test_grant_fingerprints_are_stable_and_scope_sensitive() -> None:
    a = grant_fingerprint("ABC", "role:x", "active", "/")
    assert a == grant_fingerprint("abc", "role:x", "active", "/")
    assert a != grant_fingerprint("abc", "role:x", "active", "/administrativeUnits/1")
    assert a != grant_fingerprint("abc", "role:x", "eligible", "/")
    assert len(a) == 64


def test_fingerprints_survive_between_snapshots(raws: dict[int, dict[str, Any]]) -> None:
    one, two = normalise(raws[1], SALT), normalise(raws[45], "another salt")
    # Fingerprints use raw IDs, not salted tokens: the same grant matches across snapshots.
    common = {g.fingerprint for g in one.grants} & {g.fingerprint for g in two.grants}
    assert len(common) > 240


def test_grants_to_unknown_objects_are_counted_not_invented() -> None:
    raw = {
        "schema": "adjudicator.graph-identity.v1",
        "takenAt": "2026-11-01T00:00:00Z",
        "sections": {
            "users": [
                {"id": "u1", "userPrincipalName": "a@harbourline.example", "userType": "Member"}
            ],
            "roleDefinitions": [{"id": GLOBAL_ADMIN_TEMPLATE, "templateId": GLOBAL_ADMIN_TEMPLATE}],
            "roleAssignments": [
                {"principalId": "u1", "roleDefinitionId": GLOBAL_ADMIN_TEMPLATE},
                {"principalId": "deleted", "roleDefinitionId": GLOBAL_ADMIN_TEMPLATE},
            ],
        },
    }
    n = normalise(raw, SALT)
    assert len(n.grants) == 1 and n.unresolved == 1
    assert n.counts()["globalAdmins"] == 1


def test_bad_raw_snapshots_are_refused() -> None:
    with pytest.raises(RawSnapshotProblem, match="isn't an identity snapshot"):
        normalise({"schema": "something else"}, SALT)
    with pytest.raises(RawSnapshotProblem, match="takenAt"):
        normalise({"schema": "adjudicator.graph-identity.v1"}, SALT)


# ----------------------------------------------------------------- diff


def test_diff_finds_added_and_removed_grants() -> None:
    changes = diff(["a", "b", "c"], ["b", "c", "d", "e"])
    assert [(c.change, c.fingerprint) for c in changes] == [
        ("removed", "a"),
        ("added", "d"),
        ("added", "e"),
    ]
    assert diff(["a"], ["a"]) == []


def test_story_diff_day_45_to_88(raws: dict[int, dict[str, Any]]) -> None:
    before, after = normalise(raws[45], SALT), normalise(raws[88], SALT)
    old = {g.fingerprint: g for g in before.grants}
    new = {g.fingerprint: g for g in after.grants}
    changes = diff(old, new)
    added = [new[c.fingerprint] for c in changes if c.change == "added"]
    removed = [old[c.fingerprint] for c in changes if c.change == "removed"]
    jordan = generator().oid("user:reception-lead")
    assert any(
        g.principal_object_id == jordan and g.resource_key == f"role:{GLOBAL_ADMIN_TEMPLATE}"
        for g in added
    )
    assert len(removed) == 1 and removed[0].assignment_type == "member"


def test_story_diff_day_1_to_45_shows_mail_send(raws: dict[int, dict[str, Any]]) -> None:
    before, after = normalise(raws[1], SALT), normalise(raws[45], SALT)
    old = {g.fingerprint for g in before.grants}
    resources = {r.resource_key: r for r in after.resources}
    added = [g for g in after.grants if g.fingerprint not in old]
    names = {
        resources[g.resource_key].display_name
        for g in added
        if resources[g.resource_key].privileged
    }
    assert "Microsoft Graph: Mail.Send" in names


# -------------------------------------------------------------- storage


@pytest.fixture
def seeded(engine: Engine, data_dir: Path) -> Tenant:
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        story = demo.load_story()
        tenant = demo.ensure_demo_tenant(session, story, data_dir)
        assert demo.seed_identity(session, data_dir) == 3
        session.expunge(tenant)
        return tenant


def test_storing_is_idempotent_and_ledgered(seeded: Tenant, data_dir: Path) -> None:
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        assert demo.seed_identity(session, data_dir) == 0
        snapshots = list(session.scalars(select(IdentitySnapshot)))
        assert len(snapshots) == 3
        entries = list(
            session.scalars(
                select(LedgerEntry).where(LedgerEntry.entry_type == "identity.snapshot")
            )
        )
        assert len(entries) == 3
        payload = entries[-1].payload
        assert payload["tool"] == "graph_identity"
        assert payload["completeness"] == "complete"
        assert payload["counts"]["globalAdmins"] == 7
        assert payload["unknown"] == ["pim"]
        assert {s.artifact_sha256 for s in snapshots} == {
            e.payload["artifactSha256"] for e in entries
        }


def test_a_snapshot_from_another_tenant_is_refused(seeded: Tenant, data_dir: Path) -> None:
    from adjudicator.database import get_session_factory

    raw = raw_snapshot(1)
    raw["tenantId"] = str(uuid.uuid5(uuid.NAMESPACE_URL, "another fictional tenant"))
    with get_session_factory()() as session:
        tenant = session.get(Tenant, seeded.id)
        assert tenant is not None
        with pytest.raises(SnapshotRefused, match="another tenant"):
            store_snapshot(session, tenant=tenant, raw=raw, data_dir=data_dir, actor="t")


def test_load_raw_applies_upload_limits() -> None:
    with pytest.raises(SnapshotRefused, match="readable"):
        load_raw(b"\xff\xfe not json")
    with pytest.raises(SnapshotRefused, match="readable"):
        load_raw(("[" * 200 + "]" * 200).encode())
    assert load_raw(b'\xef\xbb\xbf{"schema": "x"}') == {"schema": "x"}


def test_whois_resolves_a_token_locally(seeded: Tenant, data_dir: Path) -> None:
    from adjudicator.database import get_session_factory
    from adjudicator.redaction import token

    with get_session_factory()() as session:
        tenant = session.get(Tenant, seeded.id)
        assert tenant is not None
        label = token("user", "it-contractor@harbourline.example", tenant.redaction_salt)
        assert whois(session, data_dir, tenant, label) == [
            {
                "displayName": "IT contractor",
                "userPrincipalName": "it-contractor@harbourline.example",
            }
        ]
        assert whois(session, data_dir, tenant, "user-000000000000") == []


# ------------------------------------------------------------------ API


def test_snapshot_api(client: TestClient, seeded: Tenant) -> None:
    listing = client.get("/api/identity/snapshots").json()
    assert [s["takenAt"][:10] for s in listing["snapshots"]] == [
        "2026-11-27",
        "2026-10-15",
        "2026-09-01",
    ]
    newest = listing["snapshots"][0]
    assert newest["completeness"] == "complete" and newest["missing"] == []
    assert newest["unknowns"] == {
        "pim": "PIM eligible assignments need Microsoft Entra ID P2, and the tenant has none."
    }
    detail = client.get(f"/api/identity/snapshots/{newest['id']}").json()
    roles = detail["privilegedRoles"]
    assert roles[0]["role"]["name"] == "Global Administrator"
    assert len(roles[0]["holders"]) == 7
    assert sum(1 for h in roles[0]["holders"] if h["principal"]["enabled"] is False) == 1
    apps = {a["label"]: a for a in detail["apps"]}
    assert apps["Legacy backup agent"]["ownerCount"] == 0
    assert apps["Payroll export (fictional)"]["credentialExpiringSoon"].startswith("2026-12-06")
    assert apps["Scheduling widget"]["credentialExpired"] is True
    assert detail["guestDomains"][-1] == {
        "domain": "oldvendor-imaging.example",
        "guests": 1,
        "disabled": 0,
    }
    grants = client.get(
        f"/api/identity/snapshots/{newest['id']}/grants", params={"privileged": "true"}
    ).json()["grants"]
    assert len(grants) == newest["counts"]["privilegedGrants"] == 25
    guests = client.get(
        f"/api/identity/snapshots/{newest['id']}/grants", params={"kind": "guest"}
    ).json()["grants"]
    assert {g["principal"]["kind"] for g in guests} == {"guest"}


def test_diff_api(client: TestClient, seeded: Tenant) -> None:
    default = client.get("/api/identity/diff").json()
    assert default["from"]["takenAt"][:10] == "2026-10-15"
    assert default["to"]["takenAt"][:10] == "2026-11-27"
    first = default["added"][0]
    assert first["resource"]["name"] == "Global Administrator" and first["resource"]["privileged"]
    assert len(default["removed"]) == 1
    ids = [s["id"] for s in client.get("/api/identity/snapshots").json()["snapshots"]]
    # Order doesn't matter: the older snapshot is always "from".
    swapped = client.get("/api/identity/diff", params={"from": ids[0], "to": ids[2]}).json()
    assert swapped["from"]["takenAt"][:10] == "2026-09-01"
    names = {g["resource"]["name"] for g in swapped["added"]}
    assert "Microsoft Graph: Mail.Send" in names


def test_api_errors(client: TestClient, engine: Engine) -> None:
    assert client.get("/api/identity/snapshots").json() == {"tenant": None, "snapshots": []}
    missing = client.get(f"/api/identity/snapshots/{uuid.uuid4()}")
    assert missing.status_code == 404 and "doesn't exist" in missing.json()["detail"]
    assert client.get("/api/identity/diff").status_code == 404


def test_diff_needs_two_snapshots(client: TestClient, engine: Engine, data_dir: Path) -> None:
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        tenant = demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
        store_snapshot(session, tenant=tenant, raw=raw_snapshot(1), data_dir=data_dir, actor="t")
    response = client.get("/api/identity/diff")
    assert response.status_code == 422 and "two snapshots" in response.json()["detail"]


def test_diff_refuses_snapshots_of_different_tenants(
    client: TestClient, seeded: Tenant, data_dir: Path
) -> None:
    from adjudicator.database import get_session_factory

    other_guid = str(uuid.uuid5(uuid.NAMESPACE_URL, "second fictional tenant"))
    with get_session_factory()() as session:
        other = Tenant(
            display_name="Second (fictional)",
            tenant_guid=other_guid,
            primary_domain="second.example",
        )
        session.add(other)
        session.commit()
        raw = raw_snapshot(1)
        raw["tenantId"] = other_guid
        theirs = store_snapshot(session, tenant=other, raw=raw, data_dir=data_dir, actor="t")
        ours = session.scalars(
            select(IdentitySnapshot).where(IdentitySnapshot.tenant_id == seeded.id)
        ).first()
        assert ours is not None
        pair = {"from": str(ours.id), "to": str(theirs.snapshot.id)}
    response = client.get("/api/identity/diff", params=pair)
    assert response.status_code == 422 and "different tenants" in response.json()["detail"]


def test_nothing_identifying_leaves_the_api(client: TestClient, seeded: Tenant) -> None:
    """No raw display name, UPN, mail address or object ID appears in any response."""
    forbidden: set[str] = set()
    for day in (1, 45, 88):
        forbidden |= raw_values(raw_snapshot(day))
    forbidden = {value for value in forbidden if len(value) >= 6}
    assert len(forbidden) > 300
    listing = client.get("/api/identity/snapshots")
    bodies = [listing.text]
    for snap in listing.json()["snapshots"]:
        bodies.append(client.get(f"/api/identity/snapshots/{snap['id']}").text)
        bodies.append(client.get(f"/api/identity/snapshots/{snap['id']}/grants").text)
    bodies.append(client.get("/api/identity/diff").text)
    ids = [s["id"] for s in listing.json()["snapshots"]]
    bodies.append(client.get("/api/identity/diff", params={"from": ids[2], "to": ids[0]}).text)
    bodies.append(client.get("/api/ledger").text)
    text = "\n".join(bodies)
    leaks = sorted(value for value in forbidden if value in text)
    assert leaks == []
    # And no GUID at all, apart from our own snapshot IDs and the tenant's own IDs
    # (the tenant ID is shown on every screen already; it isn't a user or object).
    own = set(ids) | {str(seeded.id), str(seeded.tenant_guid)}
    guids = set(re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text))
    assert guids <= own, sorted(guids - own)


def test_ledger_entries_for_snapshots_are_labelled(client: TestClient, seeded: Tenant) -> None:
    page = client.get("/api/ledger").json()
    assert page["entryTypes"]["identity.snapshot"] == "Identity snapshot stored"
    types = [e["entryType"] for e in page["entries"]]
    assert types.count("identity.snapshot") == 3


# ------------------------------------------------------------------ CLI


def test_cli_imports_a_saved_snapshot(
    engine: Engine, data_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(raw_snapshot(88)), encoding="utf-8")
    assert main(["import", "identity", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Stored the identity snapshot of 2026-11-27 05:30 UTC" in out
    assert "unknown  pim: PIM eligible assignments need Microsoft Entra ID P2" in out
    assert main(["import", "identity", str(path)]) == 0
    assert "Already stored" in capsys.readouterr().out


def test_cli_collect_explains_what_it_needs(
    engine: Engine,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from adjudicator.cli import main
    from adjudicator.database import get_session_factory

    monkeypatch.delenv("ADJ_GRAPH_CLIENT_ID", raising=False)
    get_settings.cache_clear()
    assert main(["collect", "identity"]) == 2
    assert "ADJ_GRAPH_CLIENT_ID" in capsys.readouterr().err
    with get_session_factory()() as session:
        demo.ensure_demo_tenant(session, demo.load_story(), data_dir)
    assert main(["collect", "identity", "--client-id", "fictional-app"]) == 2
    assert "demo tenant is fictional" in capsys.readouterr().err


def test_cli_whois(seeded: Tenant, data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from adjudicator.cli import main
    from adjudicator.redaction import token

    salt = seeded.redaction_salt
    assert (
        main(["identity", "whois", token("user", "it-contractor@harbourline.example", salt)]) == 0
    )
    out = capsys.readouterr().out
    assert "Local lookup only" in out and "it-contractor@harbourline.example" in out
