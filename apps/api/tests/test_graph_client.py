"""The read-only Graph client and the collector, against recorded fictional responses (respx).

No network: respx intercepts every request. The recordings come from
``fixtures/harbourline-identity`` (see ``scripts/fixtures/generate_identity.py``).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from adjudicator.graph_client import (
    MAX_RETRIES,
    GraphClient,
    GraphError,
    GraphThrottled,
)
from adjudicator.graph_replay import load_recording, url_key
from adjudicator.identity import SIGN_IN_NONE_RECORDED, normalise
from adjudicator.identity_collect import (
    PIM_NO_LICENCE,
    SIGN_IN_NO_LICENCE,
    SIGN_IN_NO_PERMISSION,
    GraphPermissionError,
    collect,
    fixed_clock,
)

ROOT = Path(__file__).resolve().parents[3]
IDENTITY = ROOT / "fixtures" / "harbourline-identity"
GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN = "eyJ-fixture-token-never-printed"


def recording(day: int = 88) -> dict[str, Any]:
    return load_recording(IDENTITY / f"snapshot-day-{day:03d}.json")


def taken(rec: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(rec["takenAt"].replace("Z", "+00:00"))


Override = Callable[[httpx.Request], httpx.Response | None]


def serve(
    mock: respx.MockRouter, rec: dict[str, Any], override: Override | None = None
) -> list[httpx.Request]:
    """Answer from the recording; ``override`` may answer first."""
    responses = {url_key(k): v for k, v in rec["responses"].items()}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if override is not None:
            special = override(request)
            if special is not None:
                return special
        entry = responses.get(url_key(request.url))
        if entry is None:
            return httpx.Response(404, json={"error": {"code": "Request_ResourceNotFound"}})
        return httpx.Response(entry["status"], json=copy.deepcopy(entry["body"]))

    mock.route(host="graph.microsoft.com").mock(side_effect=handler)
    return seen


def run(
    rec: dict[str, Any], override: Override | None = None
) -> tuple[dict[str, Any], list[httpx.Request]]:
    with respx.mock(assert_all_called=False) as mock:
        seen = serve(mock, rec, override)
        with GraphClient(lambda: TOKEN, sleep=lambda _s: None) as client:
            raw = collect(client, tenant_guid=rec["tenantId"], clock=fixed_clock(taken(rec)))
    return raw, seen


def users_without_sign_in(rec: dict[str, Any]) -> httpx.Response:
    """The users list as Graph returns it when signInActivity isn't selected."""
    users = [
        {k: v for k, v in user.items() if k != "signInActivity"}
        for key, entry in sorted(rec["responses"].items())
        if url_key(key).split("?")[0].endswith("/users")
        for user in entry["body"]["value"]
    ]
    return httpx.Response(200, json={"value": users})


def plain_users(rec: dict[str, Any], request: httpx.Request) -> httpx.Response | None:
    if request.url.path.endswith("/users") and "signInActivity" not in str(request.url):
        return users_without_sign_in(rec)
    return None


def forbidden(
    code: str = "Authorization_RequestDenied", message: str = "Insufficient privileges"
) -> httpx.Response:
    return httpx.Response(403, json={"error": {"code": code, "message": message}})


# ------------------------------------------------------------------ client


def test_paging_follows_next_link() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{GRAPH}/users", params={"$top": "2"}).respond(
            json={
                "value": [{"id": "a"}, {"id": "b"}],
                "@odata.nextLink": f"{GRAPH}/users?$skiptoken=x",
            }
        )
        mock.get(f"{GRAPH}/users", params={"$skiptoken": "x"}).respond(
            json={"value": [{"id": "c"}]}
        )
        with GraphClient(lambda: TOKEN) as client:
            assert [u["id"] for u in client.all("/users?$top=2")] == ["a", "b", "c"]
            assert client.requests == 2


def test_throttling_waits_for_retry_after() -> None:
    waits: list[float] = []
    with respx.mock() as mock:
        mock.get(f"{GRAPH}/groups").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "3"}),
                httpx.Response(503, headers={"Retry-After": "1"}),
                httpx.Response(200, json={"value": [{"id": "g"}]}),
            ]
        )
        with GraphClient(lambda: TOKEN, sleep=waits.append) as client:
            assert client.all("/groups") == [{"id": "g"}]
    assert waits == [3.0, 1.0]


def test_throttling_gives_up_with_a_clear_error() -> None:
    waits: list[float] = []
    with respx.mock() as mock:
        mock.get(f"{GRAPH}/groups").respond(429, headers={"Retry-After": "500"})
        with (
            GraphClient(lambda: TOKEN, sleep=waits.append) as client,
            pytest.raises(GraphThrottled) as raised,
        ):
            client.all("/groups")
    assert len(waits) == MAX_RETRIES
    assert max(waits) == 120.0  # Retry-After is capped
    assert "still throttling" in str(raised.value)


def test_next_link_to_another_host_is_refused() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{GRAPH}/users").respond(
            json={"value": [], "@odata.nextLink": "https://attacker.example/steal"}
        )
        stolen = mock.get(host="attacker.example").respond(json={"value": []})
        with GraphClient(lambda: TOKEN) as client, pytest.raises(GraphError, match="another host"):
            client.all("/users")
        assert not stolen.called


def test_errors_and_repr_never_contain_the_token() -> None:
    with respx.mock() as mock:
        mock.get(f"{GRAPH}/users").respond(
            403, json={"error": {"code": "Denied", "message": "No."}}
        )
        with GraphClient(lambda: TOKEN) as client:
            with pytest.raises(GraphError) as raised:
                client.get("/users")
            assert TOKEN not in repr(client)
            assert TOKEN not in str(raised.value) and TOKEN not in repr(raised.value)
            assert raised.value.status == 403 and raised.value.code == "Denied"


def test_the_collector_only_ever_sends_get() -> None:
    _raw, seen = run(recording())
    assert seen and {r.method for r in seen} == {"GET"}
    assert all(r.headers["Authorization"] == f"Bearer {TOKEN}" for r in seen)


# --------------------------------------------------------------- collector


@pytest.mark.parametrize("day", [1, 45, 88])
def test_recordings_replay_completely(day: int) -> None:
    rec = recording(day)
    raw, seen = run(rec)
    asked = {url_key(r.url) for r in seen}
    assert asked == {url_key(u) for u in rec["responses"]}, "regenerate the identity fixtures"
    assert raw["missing"] == []
    assert raw["unknowns"] == {"pim": PIM_NO_LICENCE}
    assert raw["licence"] == {"entraP1": True, "entraP2": False}
    # The users list spans two pages in the recording.
    assert sum(1 for r in seen if r.url.path.endswith("/users")) == 2


def test_a_missing_required_permission_names_it() -> None:
    def deny_users(request: httpx.Request) -> httpx.Response | None:
        return forbidden() if request.url.path.endswith("/users") else None

    with pytest.raises(GraphPermissionError) as raised:
        run(recording(), deny_users)
    assert "User.Read.All" in str(raised.value)
    assert "docs/graph-permissions.md" in str(raised.value)


def test_a_missing_optional_permission_makes_the_snapshot_partial() -> None:
    def deny_grants(request: httpx.Request) -> httpx.Response | None:
        return forbidden() if request.url.path.endswith("/oauth2PermissionGrants") else None

    raw, _ = run(recording(), deny_grants)
    assert raw["missing"] == [
        {
            "section": "delegatedGrants",
            "permission": "Directory.Read.All",
            "reason": "Graph refused access (HTTP 403). Grant Directory.Read.All and run it again.",
        }
    ]
    assert "oauth2PermissionGrants" not in raw["sections"]
    normalised = normalise(raw, "salt")
    assert not normalised.complete
    assert normalised.counts()["globalAdmins"] == 7  # everything else is still there


def test_sign_in_activity_without_a_premium_licence_is_unknown_not_never() -> None:
    rec = recording()

    def no_premium(request: httpx.Request) -> httpx.Response | None:
        if "signInActivity" in str(request.url):
            return forbidden(
                "Authentication_RequestFromNonPremiumTenantOrB2CTenant",
                "Neither tenant is B2C or tenant doesn't have premium license",
            )
        return plain_users(rec, request)

    raw, _ = run(rec, no_premium)
    assert raw["unknowns"]["signInActivity"] == SIGN_IN_NO_LICENCE
    assert raw["missing"] == []
    users = [p for p in normalise(raw, "salt").principals if p.kind in ("member", "guest")]
    assert len(users) == 77
    assert all(p.last_sign_in is None for p in users)
    assert {p.sign_in_unknown_reason for p in users} == {SIGN_IN_NO_LICENCE}


def test_sign_in_activity_without_the_audit_permission_is_partial_and_unknown() -> None:
    rec = recording()

    def no_audit(request: httpx.Request) -> httpx.Response | None:
        if "signInActivity" in str(request.url):
            return forbidden()
        return plain_users(rec, request)

    raw, _ = run(rec, no_audit)
    assert raw["unknowns"]["signInActivity"] == SIGN_IN_NO_PERMISSION
    assert [m["permission"] for m in raw["missing"]] == ["AuditLog.Read.All"]
    assert len(raw["sections"]["users"]) == 77


def test_no_licence_means_sign_in_is_not_even_requested() -> None:
    rec = recording()

    def free_tenant(request: httpx.Request) -> httpx.Response | None:
        if request.url.path.endswith("/subscribedSkus"):
            return httpx.Response(
                200,
                json={"value": [{"skuPartNumber": "O365_BUSINESS_ESSENTIALS", "servicePlans": []}]},
            )
        return plain_users(rec, request)

    raw, seen = run(rec, free_tenant)
    assert not any("signInActivity" in str(r.url) for r in seen)
    assert not any("roleEligibilitySchedules" in str(r.url) for r in seen)
    assert raw["unknowns"] == {"signInActivity": SIGN_IN_NO_LICENCE, "pim": PIM_NO_LICENCE}
    assert raw["licence"] == {"entraP1": False, "entraP2": False}


def test_pim_eligibility_is_collected_with_p2() -> None:
    def p2_tenant(request: httpx.Request) -> httpx.Response | None:
        path = request.url.path
        if path.endswith("/subscribedSkus"):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "skuPartNumber": "SPE_E5",
                            "servicePlans": [{"servicePlanName": "AAD_PREMIUM_P2"}],
                        }
                    ]
                },
            )
        if path.endswith("/roleEligibilitySchedules"):
            users = next(
                v["body"]["value"] for k, v in recording()["responses"].items() if "/users" in k
            )
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": "eligible-1",
                            "principalId": users[5]["id"],
                            "roleDefinitionId": "62e90394-69f5-4237-9190-012177145e10",
                            "directoryScopeId": "/",
                            "scheduleInfo": {"expiration": {"endDateTime": "2027-01-31T00:00:00Z"}},
                        }
                    ]
                },
            )
        return None

    raw, _ = run(recording(), p2_tenant)
    assert "pim" not in raw["unknowns"]
    eligible = [g for g in normalise(raw, "salt").grants if g.assignment_type == "eligible"]
    assert len(eligible) == 1
    assert eligible[0].attributes == {"expires": "2027-01-31T00:00:00+00:00"}


def test_an_object_that_vanishes_mid_collection_is_skipped() -> None:
    rec = recording()
    group_url = next(
        k
        for k in rec["responses"]
        if "/groups/" in k and k.endswith("/members?$select=id&$top=999")
    )

    def vanish(request: httpx.Request) -> httpx.Response | None:
        if url_key(request.url) == url_key(group_url):
            return httpx.Response(404, json={"error": {"code": "Request_ResourceNotFound"}})
        return None

    raw, _ = run(rec, vanish)
    assert raw["missing"] == []
    group_id = group_url.split("/groups/")[1].split("/")[0]
    assert group_id not in raw["sections"]["groupMembers"]


def test_throttling_during_collection_is_waited_out() -> None:
    calls = {"n": 0}

    def throttle_once(request: httpx.Request) -> httpx.Response | None:
        if request.url.path.endswith("/applications") and calls["n"] == 0:
            calls["n"] += 1
            return httpx.Response(429, headers={"Retry-After": "2"})
        return None

    waits: list[float] = []
    rec = recording()
    with respx.mock(assert_all_called=False) as mock:
        serve(mock, rec, throttle_once)
        with GraphClient(lambda: TOKEN, sleep=waits.append) as client:
            raw = collect(client, tenant_guid=rec["tenantId"], clock=fixed_clock(taken(rec)))
    assert waits == [2.0]
    assert raw["missing"] == [] and len(raw["sections"]["applications"]) == 12


def test_server_errors_in_an_optional_section_are_reported() -> None:
    def broken(request: httpx.Request) -> httpx.Response | None:
        if request.url.path.endswith("/roleAssignments"):
            return httpx.Response(
                500, json={"error": {"code": "InternalServerError", "message": "Oops"}}
            )
        return None

    raw, _ = run(recording(), broken)
    assert raw["missing"][0]["section"] == "roles"
    assert raw["missing"][0]["reason"].startswith("Graph failed (HTTP 500)")
    assert "Role data" in raw["unknowns"]["pim"]


def test_none_recorded_is_not_never_signed_in() -> None:
    raw, _ = run(recording())
    normalised = normalise(raw, "salt")
    nobody = [p for p in normalised.principals if p.sign_in_unknown_reason == SIGN_IN_NONE_RECORDED]
    assert len(nobody) == 1 and nobody[0].kind == "guest"
    assert "never" not in SIGN_IN_NONE_RECORDED.lower()


def test_raw_snapshots_are_json_serialisable() -> None:
    raw, _ = run(recording(1))
    assert json.loads(json.dumps(raw))["takenAt"] == "2026-09-01T05:30:00Z"
    assert datetime.fromisoformat(raw["takenAt"].replace("Z", "+00:00")) == datetime(
        2026, 9, 1, 5, 30, tzinfo=UTC
    )
