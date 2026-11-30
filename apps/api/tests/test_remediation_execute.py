"""Direct execution of revocations, only ever against mocked Microsoft Graph.

Every Graph call goes to an ``httpx.MockTransport``. The access tokens are
fictional JWTs that only carry the claims Adjudicator reads (oid, tid, roles).
"""

from __future__ import annotations

import base64
import copy
import json
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_identity import generator, raw_snapshot

from adjudicator import demo
from adjudicator.access_review import GLOBAL_ADMIN_KEY
from adjudicator.campaigns import update_settings
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.graph_client import GraphClient
from adjudicator.identity_store import store_snapshot
from adjudicator.models import LedgerEntry, ReviewCampaign, Tenant
from adjudicator.redaction import token
from adjudicator.remediation import BLOCK_OPERATOR, GraphRequest, UnsafeRequest
from adjudicator.remediation_execute import (
    ExecutionRefused,
    GraphWriter,
    Operator,
    dry_run,
    execute,
    token_claims,
)
from adjudicator.remediation_store import remediations

BUNDLE = load_bundle(get_settings().catalog_dir)
OPERATOR = "aaaaaaaa-0000-4000-8000-00000000000a"  # fictional remediation app
ALL_ROLES = [
    "RoleManagement.ReadWrite.Directory",
    "GroupMember.ReadWrite.All",
    "Group.ReadWrite.All",
    "AppRoleAssignment.ReadWrite.All",
    "DelegatedPermissionGrant.ReadWrite.All",
]
SECRET_SIGNATURE = "not-a-real-signature-but-never-print-me"


def jwt(claims: dict[str, Any]) -> str:
    def part(value: dict[str, Any]) -> str:
        raw = json.dumps(value).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    return f"{part({'alg': 'none'})}.{part(claims)}.{SECRET_SIGNATURE}"


class FakeGraph:
    """Records requests; answers the live Global Administrator check; can fail."""

    def __init__(self, admins: list[str], fail_on: int | None = None, status: int = 403) -> None:
        self.admins = admins
        self.fail_on = fail_on
        self.status = status
        self.writes: list[tuple[str, str]] = []
        self.reads: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "graph.microsoft.com"
        assert request.headers["Authorization"].startswith("Bearer ")
        if request.method == "GET":
            self.reads.append(request.url.path)
            assert "roleAssignments" in request.url.path
            value = [{"id": f"ra-{n}", "principalId": a} for n, a in enumerate(self.admins)]
            return httpx.Response(200, json={"value": value})
        self.writes.append((request.method, request.url.path.removeprefix("/v1.0")))
        if self.fail_on is not None and len(self.writes) == self.fail_on:
            body = {
                "error": {
                    "code": "Authorization_RequestDenied",
                    "message": f"Insufficient privileges on {generator().oid('guest:msp-1')}.",
                }
            }
            return httpx.Response(self.status, json=body)
        return httpx.Response(204)


@pytest.fixture
def reviewed(engine: Engine, data_dir: Path) -> Session:
    """The demo: 7 revocations not observed in the day-88 snapshot, 1 verified."""
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    assert demo.seed_identity(session, data_dir) == 3
    assert demo.seed_access_review(session, data_dir) == 1
    return session


def _tenant(session: Session) -> Tenant:
    return session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()


def _campaign(session: Session) -> ReviewCampaign:
    return session.scalars(select(ReviewCampaign)).one()


def _entries(session: Session, entry_type: str) -> list[LedgerEntry]:
    return list(
        session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.entry_type == entry_type)
            .order_by(LedgerEntry.seq)
        )
    )


def access_token(
    session: Session, *, oid: str = OPERATOR, roles: list[str] | None = None, tid: str = ""
) -> str:
    tenant = _tenant(session)
    return jwt(
        {
            "oid": oid,
            "tid": tid or tenant.tenant_guid,
            "roles": ALL_ROLES if roles is None else roles,
        }
    )


Runner = Callable[..., Any]


@pytest.fixture
def run(reviewed: Session, data_dir: Path) -> Runner:
    """Dry run and/or execute against a FakeGraph."""

    def runner(
        graph: FakeGraph,
        *,
        step: str,
        tok: str | None = None,
        enabled: bool = True,
        confirm: str = "harbourline.example",
        now: datetime | None = None,
    ) -> Any:
        tok = tok or access_token(reviewed)
        transport = httpx.MockTransport(graph)
        reader = GraphClient(lambda: tok, transport=transport)
        common = {
            "tenant": _tenant(reviewed),
            "campaign": _campaign(reviewed),
            "data_dir": data_dir,
            "access_token": tok,
            "reader": reader,
            "enabled": enabled,
            "actor": "owner via CLI",
            "now": now,
        }
        if step == "dry-run":
            return dry_run(reviewed, **common)
        writer = GraphWriter(lambda: tok, transport=transport, sleep=lambda _s: None)
        return execute(reviewed, writer=writer, confirm_domain=confirm, **common)

    return runner


def admins() -> list[str]:
    """Global Administrators that remain: the break-glass accounts."""
    ids = generator()
    return [ids.oid("user:breakglass-01"), ids.oid("user:breakglass-02")]


# ------------------------------------------------------------------ the gate


def test_direct_execution_is_off_unless_enabled(run: Runner) -> None:
    graph = FakeGraph(admins())
    with pytest.raises(ExecutionRefused, match="Direct execution is off"):
        run(graph, step="dry-run", enabled=False)
    with pytest.raises(ExecutionRefused, match="Direct execution is off"):
        run(graph, step="execute", enabled=False)
    assert graph.writes == [] and graph.reads == []


def test_a_dry_run_is_required_first(run: Runner) -> None:
    graph = FakeGraph(admins())
    with pytest.raises(ExecutionRefused, match="Run a dry run first"):
        run(graph, step="execute")
    assert graph.writes == []


def test_the_tenant_domain_must_be_typed_back(run: Runner) -> None:
    graph = FakeGraph(admins())
    run(graph, step="dry-run")
    for wrong in ("", "harbourline.exampl", "contoso.example"):
        with pytest.raises(ExecutionRefused, match=r"--confirm-domain harbourline\.example"):
            run(graph, step="execute", confirm=wrong)
    assert graph.writes == []


def test_the_dry_run_changes_nothing_and_is_ledgered(run: Runner, reviewed: Session) -> None:
    graph = FakeGraph(admins())
    plan, lines, problems = run(graph, step="dry-run")
    assert problems == [] and graph.writes == []
    assert len(plan.runnable) == 7
    assert sum(line.startswith(("[", "")) and "Would DELETE" in line for line in lines) == 7
    [entry] = _entries(reviewed, "remediation.dry_run")
    assert entry.payload["planSha256"] == plan.hash and entry.payload["wouldChange"] == 7
    assert entry.payload["operator"] == token("id", OPERATOR, _tenant(reviewed).redaction_salt)
    assert OPERATOR not in json.dumps(entry.payload)


def test_a_changed_plan_needs_a_new_dry_run(run: Runner, reviewed: Session, data_dir: Path) -> None:
    graph = FakeGraph(admins())
    run(graph, step="dry-run")
    tenant = _tenant(reviewed)
    leaver = next(
        r.item.principal_object_id
        for r in remediations(reviewed, _campaign(reviewed))
        if r.item.resource_key == GLOBAL_ADMIN_KEY
    )
    update_settings(
        reviewed,
        tenant=tenant,
        partner_domains=[],
        break_glass_keys=[token("id", leaver, tenant.redaction_salt)],
        global_admin_limit=4,
        actor="tests",
        data_dir=data_dir,
    )
    with pytest.raises(ExecutionRefused, match="The plan changed since the last dry run"):
        run(graph, step="execute")
    assert graph.writes == []


def test_an_old_dry_run_is_not_enough(run: Runner) -> None:
    graph = FakeGraph(admins())
    run(graph, step="dry-run")
    with pytest.raises(ExecutionRefused, match="more than 24 hours old"):
        run(graph, step="execute", now=datetime.now(UTC) + timedelta(hours=25))
    assert graph.writes == []


def test_missing_permissions_stop_execution(run: Runner, reviewed: Session) -> None:
    graph = FakeGraph(admins())
    tok = access_token(reviewed, roles=["GroupMember.ReadWrite.All"])
    _plan, _lines, problems = run(graph, step="dry-run", tok=tok)
    assert problems == [
        "The remediation app is missing AppRoleAssignment.ReadWrite.All, "
        "RoleManagement.ReadWrite.Directory. Grant it as shown in docs/graph-permissions.md."
    ]
    with pytest.raises(ExecutionRefused, match="missing AppRoleAssignment"):
        run(graph, step="execute", tok=tok)
    assert graph.writes == []


def test_a_token_for_another_tenant_is_refused(run: Runner, reviewed: Session) -> None:
    graph = FakeGraph(admins())
    tok = access_token(reviewed, tid="99999999-9999-4999-8999-999999999999")
    _plan, _lines, problems = run(graph, step="dry-run", tok=tok)
    assert problems and problems[0].startswith("Signed in to another tenant")


def test_the_live_global_admin_check_can_stop_everything(run: Runner) -> None:
    leaver = generator().oid("user:former-it")
    graph = FakeGraph([leaver])  # Graph says the leaver is the only Global Administrator
    _plan, _lines, problems = run(graph, step="dry-run")
    assert "no Global Administrator would remain" in " ".join(problems)
    with pytest.raises(ExecutionRefused, match="no Global Administrator would remain"):
        run(graph, step="execute")
    assert graph.writes == []


def test_the_operator_never_changes_their_own_access(run: Runner, reviewed: Session) -> None:
    guest = next(
        r.item.principal_object_id
        for r in remediations(reviewed, _campaign(reviewed))
        if r.item.resource_name == "MSP support"
    )
    graph = FakeGraph(admins())
    tok = jwt({"oid": guest, "tid": _tenant(reviewed).tenant_guid, "scp": " ".join(ALL_ROLES)})
    plan, lines, _ = run(graph, step="dry-run", tok=tok)
    assert len(plan.runnable) == 6
    assert any(BLOCK_OPERATOR in line for line in lines)
    run(graph, step="execute", tok=tok)
    assert not [w for w in graph.writes if guest in w[1]]
    states = {r.item.resource_name: r.state for r in remediations(reviewed, _campaign(reviewed))}
    assert states["MSP support"] == "blocked"


# ------------------------------------------------------------ carrying out


def test_execution_sends_only_the_planned_requests_and_ledgers_each(
    run: Runner, reviewed: Session, data_dir: Path
) -> None:
    graph = FakeGraph(admins())
    run(graph, step="dry-run")
    outcome = run(graph, step="execute")
    assert outcome.failed is None and len(outcome.done) == 7
    methods = Counter(m for m, _ in graph.writes)
    assert methods == {"DELETE": 7}
    paths = [p for _, p in graph.writes]
    role = re.compile(r"/roleManagement/directory/roleAssignments/\w+")
    assert sum(bool(role.fullmatch(p)) for p in paths) == 1
    assert sum(p.endswith("/$ref") and "/members/" in p for p in paths) == 4
    assert sum("/appRoleAssignedTo/" in p for p in paths) == 2
    assert not any(p.startswith(("/users", "/applications")) for p in paths)
    rows = remediations(reviewed, _campaign(reviewed))
    assert Counter(r.state for r in rows) == {"executed": 7, "verified": 1}
    assert {r.mode for r in rows if r.state == "executed"} == {"direct"}
    executed = _entries(reviewed, "remediation.executed")
    assert len(executed) == 7 and not any(e.payload["alreadyGone"] for e in executed)

    # Nothing is left to do, so a second run is refused.
    run(graph, step="dry-run")
    with pytest.raises(ExecutionRefused, match="nothing left to revoke"):
        run(graph, step="execute")

    # The next snapshot verifies what was carried out.
    gone = {r.item.grant_fingerprint for r in rows}
    later = copy.deepcopy(raw_snapshot(88))
    later["takenAt"] = (datetime.now(UTC) + timedelta(days=1)).isoformat().replace("+00:00", "Z")
    _drop_grants(later, rows)
    store_snapshot(reviewed, tenant=_tenant(reviewed), raw=later, data_dir=data_dir, actor="t")
    states = Counter(r.state for r in remediations(reviewed, _campaign(reviewed)))
    assert states == {"verified": 8}, gone


def _drop_grants(raw: dict[str, Any], rows: list[Any]) -> None:
    """Remove the revoked grants from a fictional raw snapshot."""
    principals = {r.item.principal_object_id for r in rows}
    sections = raw["sections"]
    sections["roleAssignments"] = [
        a for a in sections["roleAssignments"] if a.get("principalId") not in principals
    ]
    for group_id, members in list(sections["groupMembers"].items()):
        sections["groupMembers"][group_id] = [m for m in members if m.get("id") not in principals]
    for client_id in list(sections["appRoleAssignments"]):
        if client_id in principals:
            sections["appRoleAssignments"][client_id] = []


def test_the_batch_stops_at_the_first_unexpected_error(run: Runner, reviewed: Session) -> None:
    graph = FakeGraph(admins(), fail_on=3)
    run(graph, step="dry-run")
    outcome = run(graph, step="execute")
    assert len(graph.writes) == 3  # nothing after the failure was sent
    assert len(outcome.done) == 2 and outcome.failed
    assert len(outcome.not_attempted) == 4
    assert "Insufficient privileges" in (outcome.error or "")
    assert generator().oid("guest:msp-1") not in (outcome.error or "")  # redacted
    assert SECRET_SIGNATURE not in (outcome.error or "")
    rows = remediations(reviewed, _campaign(reviewed))
    assert Counter(r.state for r in rows) == {
        "executed": 2,
        "failed": 1,
        "not_observed": 4,
        "verified": 1,
    }
    [failed] = _entries(reviewed, "remediation.failed")
    assert "user-" in failed.payload["principal"] or failed.payload["principal"]
    assert generator().oid("guest:msp-1") not in json.dumps(failed.payload)


def test_already_gone_counts_as_done(run: Runner, reviewed: Session) -> None:
    graph = FakeGraph(admins(), fail_on=1, status=404)
    run(graph, step="dry-run")
    outcome = run(graph, step="execute")
    assert outcome.failed is None
    assert len(outcome.already_gone) == 1 and len(outcome.done) == 6
    assert len(graph.writes) == 7
    first = next(iter(_entries(reviewed, "remediation.executed")))
    assert first.payload["alreadyGone"]


def test_throttling_is_retried(run: Runner) -> None:
    graph = FakeGraph(admins(), fail_on=1, status=429)
    run(graph, step="dry-run")
    outcome = run(graph, step="execute")
    assert outcome.failed is None and len(outcome.done) == 7
    assert len(graph.writes) == 8  # the throttled request was sent again


# ---------------------------------------------------------------- the writer


def test_the_writer_refuses_anything_outside_the_allow_list() -> None:
    sent: list[httpx.Request] = []
    writer = GraphWriter(
        lambda: "secret-token-value",
        transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(204)),
    )
    for request in (
        GraphRequest("DELETE", "/users/00000000-0000-4000-8000-000000000001"),
        GraphRequest("DELETE", "/groups/g1"),
        GraphRequest("PATCH", "/users/u1", {"accountEnabled": False}),
    ):
        with pytest.raises(UnsafeRequest):
            writer.send(request)
    assert sent == []
    assert "secret-token-value" not in repr(writer)


def test_token_claims_are_read_without_trusting_more_than_needed() -> None:
    claims = token_claims(jwt({"oid": OPERATOR, "tid": "x", "roles": ["A"]}))
    assert claims["oid"] == OPERATOR
    operator = Operator.from_token(jwt({"oid": OPERATOR, "tid": "x", "roles": ["A", "B"]}))
    assert operator.app_only and operator.granted == {"A", "B"}
    delegated = Operator.from_token(jwt({"oid": OPERATOR, "tid": "x", "scp": "A B"}))
    assert not delegated.app_only and delegated.granted == {"A", "B"}
    for bad in ("not-a-token", "a.b", "a.%%%.c", jwt({"tid": "x"})):
        with pytest.raises(ExecutionRefused):
            Operator.from_token(bad)
